# 九州サーファーKS 地域ブログ

https://kyushu.rss7.net/local-blog/ に、九州13ポイントのまわりの地域の話題（イベント・グルメ・街の話題・季節・歴史文化・海と環境）を毎日1本、日本時間12:00に公開する。
関東サーファーKS（`oosaka0123-sudo/kanto-surfer-ks`）の地域ブログと同じ作り。

## 6つの部署

| 部署 | 関東KS | 九州KS（ここ） | 動く時 |
|---|---|---|---|
| 1. 企画部 | `scripts/local_blog_plan.php` | `localblog.py plan` — 地域の順番（`config.json` の `rotation`）と曜日のカテゴリ、直近45日の題名・出典 | ルーティンの最初 |
| 2. 取材・執筆部 | 毎朝のルーティン（Claude） | アンチグラビティ（Google Antigravity のクラウド定期実行、2026-12-28 まではClaude）。`ROUTINE.md` | 毎日11:30 JST |
| 3. 画像部 | `scripts/local_blog_image.php`（Gemini 1日1枚、失敗したらSVG） | `image.py`（同じ: gemini-2.5-flash-image・Flex、1日1枚、呼ぶ前に予約、失敗時SVG）と `localblog.py` の SVG | 記事の push 直後 |
| 4. 検査部 | `scripts/validate_local_blog.php` | `localblog.py validate`（形式・文字数・出典・URL/HTML混入・45日の重複・1日1本） | push のたび |
| 5. 公開部 | GitHub Pages のビルド | `localblog.py build`（一覧・記事・posts.json・CSS・JS。12:00 JST 前の記事は出さない） | push・12:01・毎時53分 |
| 6. 本番配信部 | `chat-homepage` の `kanto-blog-lolipop.yml`（毎時53分にロリポップへ） | `publish.py`（同じ: 毎時53分にロリポップへ、バックアップ・照合・失敗時は元に戻す） | 12:01・毎時53分・push |

ワークフロー: `.github/workflows/kyushu-local-blog.yml`（main）と、専用ブランチに置く `content-branch/kyushu-local-blog-content.yml`。

## なぜ chat-homepage に置くか

- 九州KSの本番はロリポップ（公開フォルダ `kyushu`）で、本番への書き込みはすべてこのリポジトリのワークフロー（`CHAT_FTP_*`）から行っている。
- `kyushu-surfer-ks` は非公開で、そこからのロリポップ配信は 2026-11-29 から失敗している。このリポジトリから非公開リポジトリを読むには別のトークンが要る。
- そのため記事・画像も、このリポジトリの専用ブランチ `kyushu-local-blog`（`content/local-blog/posts/`・`content/local-blog/images/`）に置く。main には記事を置かない。

## なぜ /local-blog/ か

`/blog/` は既に「予報ブログ」（波と風の解説）が使っている。地域ブログは別の物なので `/local-blog/` に置き、予報ブログには触らない。

## 本番に追記するもの

既存ページ33枚（トップ・概要・プライバシー・お問い合わせ・送信完了・アプリ・ガイド一覧・ガイド13・地点13）に、目印つきで次を足す。

- メニュー（☰）の「サーフガイド」の後ろに `地域ブログ`（`data-ks-local-blog-link`）
- フッターのリンク列に `地域ブログ`（`data-ks-local-blog-legal`）
- 地点ページ・ガイドページのフッターの手前に `<!--ks-local-blog-cards-->…<!--/ks-local-blog-cards-->`。JSが近い地域の記事を3件まで出す。JSが動かなくても見出しと一覧へのリンクは出る

追記を外すと元のページと1バイトも違わないことを毎回確かめる。ほかのリリースでページが作り直されても、毎時53分の同期で追記が戻る。

## 安全のための決まり

- 書く場所は `local-blog/` と上の33ページだけ。削除はしない。
- ページが読むサイト内のファイル（CSS・JS・画像・リンク先）が本番にも今回の書き込みにも無ければ、何も書かずに止まる（関東で起きた「本番に無いファイルを読むページ」を出さない）。
- 書く前に置き換えるファイルをバックアップ（Actions のアーティファクト、30日）し、途中で失敗したら書き換えたページを元に戻す。
- FTPS の中身と https://kyushu.rss7.net/ の中身が一致することを確かめてから書く。
- 地域ブログは検索に出す（2026-12-13 まこ決定）。地域ブログのページは `index,follow`。robots.txt には `Allow: /local-blog/` の1行だけ、sitemap.xml には `<!--ks-local-blog-sitemap-->` の目印つきブロック（一覧と全記事のURL）だけを足す。外すと元のファイルと1バイトも違わないことを毎回確かめ、形が想定と違えば触らずに記事の公開だけ続ける。ほかの28ページの検索設定と、追記するページの robots の設定は変えない。
- 一覧は開くたびに `posts.json` を取り直し、新しい記事があれば並べ直す（スマホで古い一覧が残らない）。

## 画像（有料）

まこ承認（2026-12-11）: 関東と同じ gemini-2.5-flash-image・Flex（1枚およそ6円）、1日1枚まで。
API キーは **chat-homepage の Actions Secrets に `GEMINI_API_KEY`** として登録する（まこが登録）。無ければ何も呼ばず、SVG のまま公開する。
1日1枚を超える、別のモデルに変えるときは、まこに確認してから。

## テスト

```bash
python3 -E ops/kyushu-local-blog/test_local_blog.py   # 通信なし
python3 -E ops/kyushu-local-blog/publish.py plan DIR   # 本番を読むだけ（PRで自動）
```
