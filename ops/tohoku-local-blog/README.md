# 東北サーファーKS 地域ブログ

https://tohoku.rss7.net/local-blog/ に、東北6県・15地点のまわりの地域の話題（イベント・グルメ・街の話題・季節・歴史文化・海と環境）を毎日1本、日本時間05:00に公開する。
関東サーファーKS・沖縄サーファーOS（`ops/okinawa-local-blog/`）の地域ブログと同じ作り。人の確認なしで毎日自動（2026-12-28 まこの決定）。

## 地域タグ（まこが決めた4地域）

| タグ | 英字（絞り込み・関連記事に使う） | 地点 |
|---|---|---|
| 三陸・南部 | `sanriku` | 三沢・百石・種市・浪板 |
| 宮城 | `miyagi` | 小泉・菖蒲田浜・仙台新港 |
| 福島・いわき | `fukushima` | 北泉・岩沢・四倉 |
| 日本海 | `nihonkai` | 七里長浜・宮沢・西目・宮野浦・湯野浜 |

東北全体の話題だけ `東北全域`（`tohoku`）。地点ごとの地域は `config.json` の `areas`。

## 6つの部署

| 部署 | 東北KS（ここ） | 動く時 |
|---|---|---|
| 1. 企画部 | `localblog.py plan` — 地域の順番（`config.json` の `rotation`、4地域を交互）と曜日のカテゴリ、直近45日の題名・出典 | 毎日の手順の最初 |
| 2. 取材・執筆部 | 書き手は Google Antigravity（2027-01-03 の公開分から。それまでは Claude）。始め方は `ANTIGRAVITY_SETUP.md`。翌日の記事を1本書いて push（`ROUTINE.md`） | 毎日20:00 JST |
| 3. 画像部 | `image.py`（gemini-2.5-flash-image・Flex、記事ごとに1枚、呼ぶ前に予約、失敗時は `localblog.py` の SVG） | push と毎時の同期（1日1枚まで） |
| 4. 検査部 | `localblog.py validate`（形式・文字数・出典・URL/HTML混入・45日の重複・1日1本、`--batch` で翌週7本） | push のたび |
| 5. 公開部 | `localblog.py build`（一覧・記事・posts.json・CSS・JS・cards.js。記事の日付の05:00 JST 前は出さない＝予約公開） | push・05:01・毎時53分・関東BEST9配信のあと |
| 6. 本番配信部 | `publish.py`（ロリポップの `tohoku` フォルダの `local-blog/` へ、バックアップ・照合） | 同上 |

ワークフロー: `.github/workflows/tohoku-local-blog.yml`（main）と、専用ブランチに置く `content-branch/tohoku-local-blog-content.yml`。
記事・画像は専用ブランチ `tohoku-local-blog`（`content/local-blog/posts/`・`content/local-blog/images/`）に置く。main には記事を置かない。

## 東北サイトのページとの分担

東北サイトの既存ページは `oosaka0123-sudo/tohoku-surfer-ks` で作り、`Tohoku CMS daily delivery`（決まったファイルだけを配る）と
`Tohoku forecast refresh`（毎時、地点ページを作り直す）が配っている。ここから既存ページに書き足すと、その配信が止まったり上書きしたりするので、

- ここ（chat-homepage）が書くのは **`/local-blog/` 以下だけ**。既存ページ・`styles.css`・robots.txt・サイトマップには触れない。
- 全ページのメニューとフッターの「地域ブログ」、地点ページ・ガイドページのフッター手前の「関連記事」欄は **東北リポジトリのページ側**にある。
  「関連記事」欄は最初は隠れていて、`/local-blog/cards.js` が `posts.json` を読み、同じ地域の新しい記事を4件まで並べて表示する（記事が無ければ出ない）。
  トップページのフッター手前の「地域ブログ 新着記事」欄（`data-region="all"`）には、全地域の新しい記事を `data-limit` 件（既定4）、ヒーロー画像とタイトルのカードで並べる。
- 記事ページの最後（フッターの手前）にも「関連記事」を出す（同じ地域の記事を先に、4件まで）。
- 既存の「記事一覧」（/articles/、東北CMS）はそのまま。地域ブログとは別物。

## 見た目（まこの決まり: 追加ページもサイト共通のヘッダー・フッター・色）

- ページは本番の `styles.css` と `ts-scroll-motion`（CSS・JS）を読み、ヘッダー（TSロゴ・東北サーファーKS・☰）とフッターは**本番の /spots/ から毎回写す**。
  読めないときは保存した控え `shell.html`（2026-12-16 に東北リポジトリのビルドから写したもの）を使う。リンクは絶対パスに直し、まだ無ければ
  メニューの「サーフポイントガイド」とフッターの「サーフガイド」の後ろに「地域ブログ」を足す。
- 本文は `local-blog.css`（`.tlb-` で始まるクラスだけ）で、サイトの色（背景 #082331、パネル #0a2937、文字 #f4efe6、アクセント #f45d43）をそのまま使う。白背景にはしない。

## 安全のための決まり

- 書く場所は `local-blog/` だけ。削除はしない。
- ページが読むサイト内のファイル（CSS・JS・画像・リンク先）が本番にも今回の書き込みにも無ければ、何も書かずに止まる。
- 書く前に置き換えるファイルをバックアップ（Actions のアーティファクト、30日）。
- FTPS の中身と https://tohoku.rss7.net/ の中身が一致することを確かめてから書く。
- 地域ブログのページは検索に出す（`index,follow`、まこの決定 2026-12-13「検索に出す」に合わせた）。一覧と記事のURLは地域ブログ専用の `local-blog/sitemap.xml` に書く。サイト全体の robots.txt と sitemap.xml は毎日の記事配信（tohoku-cms-daily）が作るので、ここでは変えない。
- 一覧は開くたびに `posts.json` を取り直し、新しい記事があれば並べ直す（スマホで古い一覧が残らない）。

## 画像（有料）

gemini-2.5-flash-image・Flex（1枚およそ3円）、記事ごとに1枚。キーは chat-homepage の Actions Secrets の `GEMINI_API_KEY`（九州・沖縄と共用）。
今日と明日の日付の記事だけを自動で選び、1つの公開日に1枚まで（月およそ90円）。同じ日付で二重に払わない。まとめて作るときは `Tohoku local blog` の手動実行に記事IDを渡す（`batch_posts`、1回7枚まで）。
入力画像は送らず、記事の場所・時間帯・季節・題名と要約から新しくセミリアルの絵を描く。人・文字・ロゴは描かない。失敗したらSVGのまま。

## テスト

```bash
python3 -E ops/tohoku-local-blog/test_local_blog.py   # 通信なし
python3 -E ops/tohoku-local-blog/publish.py plan DIR   # 本番を読むだけ（PRで自動）
```
