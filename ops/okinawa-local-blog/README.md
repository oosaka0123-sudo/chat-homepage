# 沖縄サーファーOS 地域ブログ

https://okinawa.rss7.net/local-blog/ に、沖縄本島12地点のまわりの地域の話題（イベント・グルメ・街の話題・季節・歴史文化・海と環境）を毎日1本、日本時間05:00に公開する。
関東サーファーKS（`oosaka0123-sudo/kanto-surfer-ks`）・九州サーファーKS（`ops/kyushu-local-blog/`）の地域ブログと同じ作りで、確認は関東と同じ「週1回のまとめ」。

## 6つの部署

| 部署 | 関東KS | 沖縄OS（ここ） | 動く時 |
|---|---|---|---|
| 1. 企画部 | `scripts/local_blog_plan.php` | `localblog.py plan` — 地域の順番（`config.json` の `rotation`）と曜日のカテゴリ、直近45日の題名・出典 | 土曜の準備の最初 |
| 2. 取材・執筆部 | 土曜のまとめ（Claude） | 毎週土曜に翌日曜〜土曜の7本を用意し、まこに1回まとめて確認（`ROUTINE.md`） | 土曜 |
| 3. 画像部 | `scripts/local_blog_image.php`（Gemini、週のまとめで7枚） | `image.py`（同じ: gemini-2.5-flash-image・Flex、記事ごとに1枚、呼ぶ前に予約、失敗時SVG）と `localblog.py` の SVG | まこの「はい」のあと手動で起動 |
| 4. 検査部 | `scripts/validate_local_blog.php` | `localblog.py validate`（形式・文字数・出典・URL/HTML混入・45日の重複・1日1本、`--batch` で翌週7本） | push のたび |
| 5. 公開部 | GitHub Pages のビルド | `localblog.py build`（一覧・記事・posts.json・CSS・JS。記事の日付の05:00 JST 前は出さない＝予約公開） | push・05:01・毎時53分・波の配信のあと |
| 6. 本番配信部 | `chat-homepage` の `kanto-blog-lolipop.yml` | `publish.py`（ロリポップへ、バックアップ・照合・失敗時は元に戻す） | 同上 |

ワークフロー: `.github/workflows/okinawa-local-blog.yml`（main）と、専用ブランチに置く `content-branch/okinawa-local-blog-content.yml`。

## なぜ chat-homepage に置くか

- 沖縄OSの本番はロリポップ（公開フォルダ `okinawa`）で、本番への書き込みはこのリポジトリのワークフロー（`CHAT_FTP_*`）から行っている（`Deploy Okinawa only`、予報ブログのリリース）。
- `okinawa-surfer-ks` は非公開で、このリポジトリから読むには別のトークンが要る。
- そのため記事・画像は、このリポジトリの専用ブランチ `okinawa-local-blog`（`content/local-blog/posts/`・`content/local-blog/images/`）に置く。main には記事を置かない。

## なぜ /local-blog/ か

`/blog/` は既に「予報ブログ」が使っている。地域ブログは別の物なので `/local-blog/` に置き、予報ブログとそのワークフロー（`okinawa-blog-*.yml`、`ops/okinawa-blog-release/`）には触らない。

## 見た目（まこの決まり: 追加ページもサイト共通のヘッダー・フッター・色）

- ページは本番の `styles.css` と `app.js`（☰メニュー）を読み、ヘッダー（ロゴ・Okinawa Surf・☰）とフッター（OS / OKINAWA SURFER、スポット・ガイド・サイト情報）は**本番の /about/ から毎回写す**。
  読めないときは保存した控え `shell.html`（2026-12-13 の検査ビルドから写したもの）を使う。リンクは絶対パスに直し、「ブログ」のすぐ後ろに「地域ブログ」を足す。
- 本文は `local-blog.css`（`.olb-` で始まるクラスだけ）で、サイトの色（`--bg #082331`、`--panel`、`--wave #f45d43` など）をそのまま使う。白背景にはしない。

## 本番に追記するもの

既存ページ29枚（トップ・概要・お問い合わせ・プライバシー・ライター・地点12・ガイド12）に、目印つきで次を足す。

- メニュー（☰）の「ブログ」のすぐ後ろに `地域ブログ`（`data-os-local-blog-link`）
- フッターのサイト情報の「ブログ」のすぐ後ろに `地域ブログ`（`data-os-local-blog-legal`）
- 地点ページ・ガイドページのフッターの手前に `<!--os-local-blog-cards-->…<!--/os-local-blog-cards-->`。JSが近い地域の記事を3件まで出す

追記を外すと元のページと1バイトも違わないことを毎回確かめる。

### 波の配信との関係

`Deploy Okinawa only`（1日2回＋取りこぼしの再実行）はページを作り直して上書きし、書いた直後に本番と1バイトずつ照合する。

- 波の配信（`okinawa-only-publish.yml`、`okinawa-cloud-schedule.yml`）が待機中・実行中のあいだは既存ページに書かない（最大10分待つ。それでも動いていれば `local-blog/` だけ書く）。書く直前にもう一度確かめる。
- 波の配信が終わるたびに（`workflow_run`）このワークフローが動き、追記をし直す。追記が消えているのは数分だけ。
- 途中で失敗したときは、こちらが書いたままのページだけを元に戻す（波の配信が先に書き直したページは新しい方を残す）。

## 安全のための決まり

- 書く場所は `local-blog/` と上の29ページだけ。削除はしない。予報ブログ（`/blog/`）・`styles.css`・`app.js` には書かない。
- ページが読むサイト内のファイル（CSS・JS・画像・リンク先）が本番にも今回の書き込みにも無ければ、何も書かずに止まる。
- 書く前に置き換えるファイルをバックアップ（Actions のアーティファクト、30日）。
- FTPS の中身と https://okinawa.rss7.net/ の中身が一致することを確かめてから書く。
- 地域ブログのページは検索に出す（`index,follow`、まこの決定 2026-12-13「検索に出す」に合わせた）。一覧と記事のURLは地域ブログ専用の `local-blog/sitemap.xml` に書く。サイト全体の robots.txt と sitemap.xml は波の配信が作るので、ここでは変えない（robots.txt への Sitemap 行は okinawa-surfer-ks 側で足す）。追記するページの robots の設定は変えない。
- 一覧は開くたびに `posts.json` を取り直し、新しい記事があれば並べ直す（スマホで古い一覧が残らない）。

## 画像（有料）

関東と同じ gemini-2.5-flash-image・Flex（1枚およそ3円）、記事ごとに1枚。キーは chat-homepage の Actions Secrets の `GEMINI_API_KEY`（九州と共用、登録済み）。
**自動では作らない。** 毎週の確認でまこが「はい」と答えた記事IDだけを、`Okinawa local blog` の手動実行（`batch_posts`）に渡して作る（1回7枚まで、約21円）。
入力画像は送らず、記事の場所・時間帯・季節・題名と要約から新しくセミリアルの絵を描く。人・文字・ロゴは描かない。失敗したらSVGのまま。

## テスト

```bash
python3 -E ops/okinawa-local-blog/test_local_blog.py   # 通信なし
python3 -E ops/okinawa-local-blog/publish.py plan DIR   # 本番を読むだけ（PRで自動）
```
