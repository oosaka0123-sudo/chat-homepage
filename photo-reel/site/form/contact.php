<?php
/**
 * PHOTO REEL 問い合わせ・注文フォームの受け口（ロリポップ / PHP 8 向け）
 *
 * GET  contact.php?action=token  … フォーム用の使い捨てトークンを返す（JSON）
 * POST contact.php               … 送信を受け付け、管理者へ通知・送信者へ自動返信・CSVへ記録
 *
 * 外部ライブラリなし。設定は config.php（config.sample.php をコピー）。
 */
declare(strict_types=1);

mb_language('uni'); // UTF-8で送る（ISO-2022-JPだと①や髙などが文字化けするため）
mb_internal_encoding('UTF-8');
date_default_timezone_set('Asia/Tokyo');

$configFile = __DIR__ . '/config.php';
if (!is_file($configFile)) {
    http_response_code(503);
    header('Content-Type: application/json; charset=UTF-8');
    header('Cache-Control: no-store');
    exit(json_encode(['ok' => false, 'paused' => true, 'message' => 'お問い合わせ受付は準備中です。'], JSON_UNESCAPED_UNICODE));
}
$C = require $configFile;
// キーが未設定のロボット対策は無効扱い（自動返信も止まる）
if ($C['captcha_provider'] !== 'none' && ($C['captcha_site_key'] === '' || $C['captcha_secret'] === '')) {
    $C['captcha_provider'] = 'none';
}

/* ---------- 共通 ---------- */

function wants_json(): bool
{
    $a = $_SERVER['HTTP_ACCEPT'] ?? '';
    return strpos($a, 'application/json') !== false
        || (($_SERVER['HTTP_X_REQUESTED_WITH'] ?? '') === 'fetch');
}

function respond(int $code, array $body): void
{
    http_response_code($code);
    header('X-Content-Type-Options: nosniff');
    header('Cache-Control: no-store');
    if (wants_json() || ($_SERVER['REQUEST_METHOD'] ?? '') === 'GET') {
        header('Content-Type: application/json; charset=UTF-8');
        echo json_encode($body, JSON_UNESCAPED_UNICODE);
        exit;
    }
    // JavaScript なしで送られた場合
    global $C;
    if (!empty($body['ok'])) {
        header('Location: ' . $C['thanks_url'] . '?no=' . rawurlencode($body['receipt'] ?? ''), true, 303);
        exit;
    }
    header('Content-Type: text/html; charset=UTF-8');
    $msgs = array_map('htmlspecialchars', $body['errors'] ?? [$body['message'] ?? 'エラーが発生しました。']);
    echo '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        . '<title>送信できませんでした｜PHOTO REEL</title><body style="font-family:sans-serif;padding:24px">'
        . '<h1 style="font-size:18px">送信できませんでした</h1><ul><li>' . implode('</li><li>', $msgs) . '</li></ul>'
        . '<p><a href="javascript:history.back()">戻って修正する</a></p></body>';
    exit;
}

function client_ip(): string
{
    // ロリポップでは REMOTE_ADDR が利用者のIP。X-Forwarded-For は偽装できるので使わない。
    return $_SERVER['REMOTE_ADDR'] ?? '0.0.0.0';
}

function one_line(string $s, int $max): string
{
    $s = preg_replace('/[\x00-\x1F\x7F]/u', ' ', $s) ?? '';   // 改行・制御文字を消す（メールヘッダー注入対策）
    return mb_substr(trim($s), 0, $max);
}

function multi_line(string $s, int $max): string
{
    $s = str_replace(["\r\n", "\r"], "\n", $s);
    $s = preg_replace('/[\x00-\x08\x0B-\x1F\x7F]/u', '', $s) ?? '';
    return mb_substr(trim($s), 0, $max);
}

function data_dir(array $C): string
{
    $d = $C['data_dir'];
    if (!is_dir($d)) {
        @mkdir($d, 0700, true);
    }
    return $d;
}

/* ---------- トークン（改ざん防止＋送信までの時間チェック） ---------- */

function make_token(array $C): string
{
    $t = (string) time();
    $n = bin2hex(random_bytes(8));
    return $t . '.' . $n . '.' . hash_hmac('sha256', $t . '.' . $n, $C['secret']);
}

function check_token(array $C, string $tok): ?string
{
    $p = explode('.', $tok);
    if (count($p) !== 3) {
        return 'フォームの有効期限が切れました。ページを再読み込みしてもう一度送信してください。';
    }
    [$t, $n, $sig] = $p;
    if (!hash_equals(hash_hmac('sha256', $t . '.' . $n, $C['secret']), $sig)) {
        return 'フォームの有効期限が切れました。ページを再読み込みしてもう一度送信してください。';
    }
    $age = time() - (int) $t;
    if ($age < $C['min_seconds']) {
        return '送信が早すぎます。数秒おいてからもう一度送信してください。';
    }
    if ($age > $C['max_seconds']) {
        return 'フォームの有効期限が切れました。ページを再読み込みしてもう一度送信してください。';
    }
    return null;
}

/* ---------- 回数制限 ---------- */

function rate_limited(array $C): bool
{
    $file = data_dir($C) . '/ratelimit.json';
    $fp = fopen($file, 'c+');
    if (!$fp) {
        return false; // 記録できないときは止めない（通知は送る）
    }
    flock($fp, LOCK_EX);
    $raw = stream_get_contents($fp);
    $db = json_decode($raw ?: '{}', true) ?: [];
    $now = time();
    $ip = hash('sha256', client_ip() . $C['secret']); // IPはハッシュで保存
    foreach ($db as $k => $list) {
        $db[$k] = array_values(array_filter($list, fn($x) => $x > $now - 86400));
        if (!$db[$k]) {
            unset($db[$k]);
        }
    }
    $mine = $db[$ip] ?? [];
    $all = $db['_global'] ?? [];
    $in10 = count(array_filter($mine, fn($x) => $x > $now - 600));
    $blocked = $in10 >= $C['limit_per_ip_10min']
        || count($mine) >= $C['limit_per_ip_day']
        || count($all) >= $C['limit_global_day'];
    if (!$blocked) {
        $db[$ip] = array_merge($mine, [$now]);
        $db['_global'] = array_merge($all, [$now]);
    }
    ftruncate($fp, 0);
    rewind($fp);
    fwrite($fp, json_encode($db));
    flock($fp, LOCK_UN);
    fclose($fp);
    return $blocked;
}

/* ---------- CAPTCHA ---------- */

function verify_captcha(array $C, string $response): bool
{
    $prov = $C['captcha_provider'];
    if ($prov === 'none') {
        return true;
    }
    if ($response === '') {
        return false;
    }
    $url = $prov === 'turnstile'
        ? 'https://challenges.cloudflare.com/turnstile/v0/siteverify'
        : 'https://www.google.com/recaptcha/api/siteverify';
    $ctx = stream_context_create(['http' => [
        'method'  => 'POST',
        'header'  => "Content-Type: application/x-www-form-urlencoded\r\n",
        'content' => http_build_query(['secret' => $C['captcha_secret'], 'response' => $response, 'remoteip' => client_ip()]),
        'timeout' => 8,
    ]]);
    $res = @file_get_contents($url, false, $ctx);
    $j = json_decode($res ?: '', true);
    if (empty($j['success'])) {
        return false;
    }
    if ($prov === 'recaptcha' && isset($j['score']) && $j['score'] < $C['recaptcha_min_score']) {
        return false;
    }
    return true;
}

/* ---------- メール ---------- */

function send_mail(array $C, string $to, string $subject, string $body, ?string $replyTo = null): bool
{
    $from = mb_encode_mimeheader($C['from_name'], 'UTF-8') . ' <' . $C['from_email'] . '>';
    $headers = "From: {$from}\r\n";
    if ($replyTo) {
        $headers .= "Reply-To: {$replyTo}\r\n";
    }
    $headers .= "X-Mailer: PHOTO-REEL-Form\r\n";
    $headers = rtrim($headers, "\r\n");
    // -f でエンベロープ送信者を SPF のあるドメインにする（迷惑メール判定対策・届かなかった時の戻り先）
    $envelope = (string) ($C['envelope_from'] ?? $C['from_email']);
    return mb_send_mail($to, $subject, $body, $headers, '-f' . $envelope);
}

/* ---------- 記録 ---------- */

function csv_safe(string $s): string
{
    // 表計算ソフトで開いた時に数式として動かないようにする
    return preg_match('/^[=+\-@\t\r]/', $s) ? "'" . $s : $s;
}

function log_inquiry(array $C, array $row): void
{
    $file = data_dir($C) . '/inquiries.csv';
    $new = !is_file($file);
    $fp = fopen($file, 'a');
    if (!$fp) {
        return;
    }
    flock($fp, LOCK_EX);
    if ($new) {
        fwrite($fp, "\xEF\xBB\xBF"); // Excelで文字化けしないように
        fputcsv($fp, array_keys($row), ',', '"', '');
    }
    fputcsv($fp, array_map(fn($v) => csv_safe((string) $v), array_values($row)), ',', '"', '');
    flock($fp, LOCK_UN);
    fclose($fp);
}

/* ---------- 入口 ---------- */

$method = $_SERVER['REQUEST_METHOD'] ?? 'GET';

if ($method === 'GET' && ($_GET['action'] ?? '') === 'token') {
    respond(200, [
        'token'    => make_token($C),
        'captcha'  => $C['captcha_provider'],
        'site_key' => $C['captcha_site_key'],
    ]);
}

if ($method !== 'POST') {
    respond(405, ['ok' => false, 'message' => 'POSTで送信してください。']);
}

// 送信元ページの確認（他サイトからの送信を断る）
$origin = $_SERVER['HTTP_ORIGIN'] ?? '';
if ($origin === '') {
    // Origin を送らないブラウザ向けに Referer の先頭部分で代用する
    $ref = (string) ($_SERVER['HTTP_REFERER'] ?? '');
    if (preg_match('#^(https?://[^/]+)#i', $ref, $m)) {
        $origin = $m[1];
    }
}
if ($C['allowed_origins'] && !in_array($origin, $C['allowed_origins'], true)) {
    respond(403, ['ok' => false, 'message' => 'このページからは送信できません。']);
}

// ロボット用の見えない欄に入力があれば、成功したふりをして何もしない
if (trim((string) ($_POST['website'] ?? '')) !== '') {
    respond(200, ['ok' => true, 'receipt' => 'PR-000000-0000']);
}

$err = check_token($C, (string) ($_POST['token'] ?? ''));
if ($err) {
    respond(400, ['ok' => false, 'errors' => [$err]]);
}

$captchaResp = (string) ($_POST['cf-turnstile-response'] ?? $_POST['g-recaptcha-response'] ?? '');
if (!verify_captcha($C, $captchaResp)) {
    respond(400, ['ok' => false, 'errors' => ['ロボットではないことの確認ができませんでした。ページを再読み込みしてもう一度お試しください。']]);
}

/* 入力の読み取りと確認 */
$opt = [
    'inquiry_type' => ['estimate' => 'お見積り', 'order' => 'ご注文', 'question' => 'ご質問', 'other' => 'その他'],
    'plan'         => ['trial' => '初回お試し10秒', 'standard' => 'スタンダード15秒', 'premium' => 'プレミアム30秒', 'monthly' => '月額4本', 'undecided' => '未定・相談したい'],
    'usage'        => ['instagram' => 'Instagramリール', 'tiktok' => 'TikTok・YouTubeショート', 'amazon' => 'Amazon商品動画', 'sns_ad' => 'SNS広告', 'store' => '店舗・サービス紹介', 'other' => 'その他'],
    'photos'       => ['ready' => 'そろっている', 'some' => '一部ある', 'none' => 'これから用意する'],
    'portfolio'    => ['yes' => '掲載してよい', 'no' => '掲載しない', 'later' => '完成後に決めたい'],
];

$in = [
    'name'          => one_line((string) ($_POST['name'] ?? ''), 50),
    'company'       => one_line((string) ($_POST['company'] ?? ''), 80),
    'email'         => one_line((string) ($_POST['email'] ?? ''), 254),
    'tel'           => one_line((string) ($_POST['tel'] ?? ''), 20),
    'inquiry_type'  => (string) ($_POST['inquiry_type'] ?? ''),
    'plan'          => (string) ($_POST['plan'] ?? 'undecided'),
    'usage'         => array_values(array_intersect((array) ($_POST['usage'] ?? []), array_keys($opt['usage']))),
    'product'       => multi_line((string) ($_POST['product'] ?? ''), 1000),
    'deadline'      => one_line((string) ($_POST['deadline'] ?? ''), 100),
    'photos'        => (string) ($_POST['photos'] ?? ''),
    'material_url'  => one_line((string) ($_POST['material_url'] ?? ''), 500),
    'reference_url' => one_line((string) ($_POST['reference_url'] ?? ''), 500),
    'message'       => multi_line((string) ($_POST['message'] ?? ''), 2000),
    'portfolio'     => (string) ($_POST['portfolio'] ?? 'later'),
    'agree'         => !empty($_POST['agree']),
];

$errors = [];
if ($in['name'] === '') {
    $errors[] = 'お名前を入力してください。';
}
if (!filter_var($in['email'], FILTER_VALIDATE_EMAIL)) {
    $errors[] = 'メールアドレスを正しく入力してください。';
}
if ($in['tel'] !== '' && !preg_match('/^[0-9０-９+\-－() ]{6,20}$/u', $in['tel'])) {
    $errors[] = '電話番号は数字とハイフンで入力してください。';
}
if (!isset($opt['inquiry_type'][$in['inquiry_type']])) {
    $errors[] = 'お問い合わせの種類を選んでください。';
}
if (!isset($opt['plan'][$in['plan']])) {
    $in['plan'] = 'undecided';
}
if (!isset($opt['photos'][$in['photos']])) {
    $in['photos'] = 'none';
}
if (!isset($opt['portfolio'][$in['portfolio']])) {
    $in['portfolio'] = 'later';
}
if ($in['product'] === '') {
    $errors[] = '商品・サービスの内容を入力してください。';
}
foreach (['material_url' => '写真の共有リンク', 'reference_url' => '参考動画のURL'] as $k => $label) {
    if ($in[$k] !== '' && !preg_match('#^https?://[^\s<>"]+$#i', $in[$k])) {
        $errors[] = "{$label}は https:// から始まるURLで入力してください。";
    }
}
// 本文中のURLが多すぎる送信はスパムとみなす
if (preg_match_all('#https?://#i', $in['product'] . ' ' . $in['message']) > 3) {
    $errors[] = '本文に含めるURLは3つまでにしてください。';
}
// 日本語を含まない送信はスパムとみなす（ロボット対策のキーが無い間の主な防ぎ）
if (!preg_match('/[\x{3040}-\x{30FF}\x{4E00}-\x{9FFF}]/u', $in['name'] . $in['product'] . $in['message'])) {
    $errors[] = '日本語でご記入ください。';
}
// メール欄にURLや複数アドレスを入れる送信を断る
if (preg_match('#https?://|,|;#i', $in['email'])) {
    $errors[] = 'メールアドレスを正しく入力してください。';
}
if (!$in['agree']) {
    $errors[] = 'プライバシーポリシーへの同意が必要です。';
}
if ($errors) {
    respond(422, ['ok' => false, 'errors' => $errors]);
}

if (rate_limited($C)) {
    respond(429, ['ok' => false, 'errors' => ['短い時間に送信が続いたため、受付を一時停止しています。しばらくしてからお試しいただくか、時間をおいて再度お送りください。']]);
}

/* 受付番号と通知 */
$receipt = 'PR-' . date('ymd') . '-' . strtoupper(bin2hex(random_bytes(2)));
$receivedAt = date('Y-m-d H:i');
$usageText = $in['usage'] ? implode('、', array_map(fn($u) => $opt['usage'][$u], $in['usage'])) : '（未選択）';

$adminBody = <<<TXT
PHOTO REEL にお問い合わせが届きました。

受付番号　：{$receipt}
受付日時　：{$receivedAt}
種類　　　：{$opt['inquiry_type'][$in['inquiry_type']]}
プラン　　：{$opt['plan'][$in['plan']]}
使う場所　：{$usageText}

お名前　　：{$in['name']}
会社・屋号：{$in['company']}
メール　　：{$in['email']}
電話　　　：{$in['tel']}

■商品・サービスの内容
{$in['product']}

希望納期　：{$in['deadline']}
写真の準備：{$opt['photos'][$in['photos']]}
写真リンク：{$in['material_url']}
参考動画　：{$in['reference_url']}
実績掲載　：{$opt['portfolio'][$in['portfolio']]}

■メッセージ
{$in['message']}

---
このメールに返信すると、お客様（{$in['email']}）宛てになります。
※写真リンク・参考動画のURLは、お客様が入力したものです。開く前に送り主と内容を確認してください。
TXT;

$adminSubject = "【PHOTO REEL】{$opt['inquiry_type'][$in['inquiry_type']]} {$receipt}（{$in['name']}様）";
$sentAdmin = send_mail($C, $C['admin_to'], $adminSubject, $adminBody, $in['email']);

// 自動返信: 入力内容は一切含めない（フォームを悪用したスパム配信の踏み台にされないため）
$sentReply = false;
if ($C['auto_reply'] && $C['captcha_provider'] !== 'none') {
    $sig = $C['signature_contact'] !== '' ? "\n" . $C['signature_contact'] : '';
    $replyBody = <<<TXT
このたびは PHOTO REEL にお問い合わせいただき、ありがとうございます。
以下の受付番号でお問い合わせを承りました。

受付番号：{$receipt}

内容を確認のうえ、1営業日以内に担当よりメールでご連絡いたします。
お問い合わせの際は、上記の受付番号をお知らせください。

※このメールは送信専用のアドレスから自動でお送りしています。
※お心当たりがない場合は、お手数ですがこのメールを破棄してください。

--
PHOTO REEL（フォトリール）
写真から作るショート動画制作
https://photo-reel.rss7.net/{$sig}
TXT;
    $sentReply = send_mail($C, $in['email'], '【PHOTO REEL】お問い合わせを受け付けました（' . $receipt . '）', $replyBody);
}

log_inquiry($C, [
    'receipt'       => $receipt,
    'received_at'   => date('Y-m-d H:i:s'),
    'status'        => '新規',
    'inquiry_type'  => $opt['inquiry_type'][$in['inquiry_type']],
    'plan'          => $opt['plan'][$in['plan']],
    'usage'         => $usageText,
    'name'          => $in['name'],
    'company'       => $in['company'],
    'email'         => $in['email'],
    'tel'           => $in['tel'],
    'product'       => $in['product'],
    'deadline'      => $in['deadline'],
    'photos'        => $opt['photos'][$in['photos']],
    'material_url'  => $in['material_url'],
    'reference_url' => $in['reference_url'],
    'portfolio'     => $opt['portfolio'][$in['portfolio']],
    'message'       => $in['message'],
    'admin_mail'    => $sentAdmin ? 'sent' : 'FAILED',
    'auto_reply'    => $sentReply ? 'sent' : 'off',
]);

if (!$sentAdmin) {
    // 通知に失敗しても受付は記録済み。送信者には成功として返すが、記録に FAILED を残す。
    error_log("PHOTO REEL form: admin mail failed for {$receipt}");
}

respond(200, ['ok' => true, 'receipt' => $receipt, 'auto_reply' => $sentReply]);
