<?php
/**
 * PHOTO REEL 問い合わせフォーム 設定ファイル（見本）
 *
 * 使い方: このファイルを config.php という名前でコピーし、【要決定】の値を入れる。
 * config.php はリポジトリに入れない（.gitignore 済み）。秘密の値はサーバー上だけに置く。
 */
return [
    // ---- 送り先・送信元 ----
    // 問い合わせが届くアドレス（まこさんのGmail）。【要決定】
    'admin_to'    => 'CHANGE_ME@example.com',
    // 送信元アドレス。ロリポップでは自分のドメインのアドレスにする（例: info@photo-reel.rss7.net）。
    // ロリポップの管理画面で同じアドレスのメールボックスを作っておくと、届かなかった時の戻りメールを受け取れる。
    'from_email'  => 'info@photo-reel.rss7.net', // 決定済み
    'from_name'   => 'PHOTO REEL',
    // 配送上の送信者（Return-Path）。photo-reel.rss7.net には SPF が無いため、SPF のある rss7.net を使う。
    // 表示上の From は上の from_email のまま。rss7.net と photo-reel.rss7.net は同じ組織ドメインなので DMARC も揃う。
    // photo-reel.rss7.net に SPF（v=spf1 include:_spf.lolipop.jp ~all）を足したら from_email と同じにしてよい。
    'envelope_from' => 'info@rss7.net',
    // 自動返信メールの署名に出す連絡先（空欄なら出さない）。
    'signature_contact' => '',

    // ---- スパム対策 ----
    // 'turnstile'（Cloudflare）, 'recaptcha'（Google reCAPTCHA v3）, 'none'
    // 'none' の間は自動返信メールを送らない（フォームの悪用でスパムの踏み台にされるのを防ぐため）。
    // 決定: Cloudflare Turnstile。サイトキーと秘密キーを入れるまでは自動で 'none' 扱い（自動返信も止まる）。
    'captcha_provider' => 'turnstile',
    'captcha_site_key' => '',
    'captcha_secret'   => '',
    'recaptcha_min_score' => 0.5,

    // 送信者への自動返信（captcha_provider が 'none' 以外のときだけ有効）
    'auto_reply' => true,

    // フォームの改ざん防止に使う秘密の文字列（32文字以上のランダム文字列）。【要決定・必須】
    // 例: php -r "echo bin2hex(random_bytes(32));"
    'secret' => 'CHANGE_ME_TO_A_LONG_RANDOM_STRING',

    // 送信の回数制限
    'limit_per_ip_10min' => 3,
    'limit_per_ip_day'   => 10,
    'limit_global_day'   => 60,
    // 画面を開いてから送信までの最短秒数（ロボット対策）
    'min_seconds' => 4,
    // 送信フォームの有効時間（秒）
    'max_seconds' => 86400,

    // ---- 保存先 ----
    // 受付の記録（CSV）と回数制限の記録を置くフォルダ。公開フォルダの外が理想。
    // ロリポップで公開フォルダの外に置けない場合は、同梱の data/.htaccess で外から見えなくする。
    'data_dir' => __DIR__ . '/data',

    // ---- 画面 ----
    'thanks_url' => '/thanks.html',
    // 送信元として許可するページのドメイン（空なら確認しない）
    'allowed_origins' => ['https://photo-reel.rss7.net'],
];
