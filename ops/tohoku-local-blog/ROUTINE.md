# 東北 地域ブログ 週のまとめと毎日の確認

関東と同じく、まこの確認は**週1回**。土曜に翌日曜〜土曜の7本を検査まで用意し、全文と画像代をまとめて1回だけ確認する。
「はい」が出るまで、記事の push・画像の生成（有料）・予約はしない。push は書き込み権限のあるこのタスクのスレッドで行う。

## 守ること

- 書いてよいのは、出典ページを自分で開いて本文で確かめた事実だけ。推測・記憶・検索結果の見出しだけで書かない。
- 出典は公式（自治体、観光協会・観光物産協会、施設・主催者の公式サイト、県）を最優先。できれば2つ。個人ブログ・まとめサイト・SNSの噂は出典にしない。
- 日時・料金・駐車場などの値は出典ページの値だけ。ページ同士で食い違う値は書かない。イベントは記事の日付の時点で終わっていないものだけ。
- 波・うねり・ポイントのコンディションは書かない（波は /blog/ の予報ブログの役目）。
- 私人の名前、未発表の情報、事件・事故の被害者の詳細、政治的な主張、原発・震災の被害をめぐる論争、広告の約束は書かない。
- 出典の文章を丸写ししない。自分の言葉で、短く、サーファー目線（海上がりに寄れる、朝イチの前後など）で。
- 書くのは `oosaka0123-sudo/chat-homepage` の専用ブランチ `tohoku-local-blog` の `content/local-blog/posts/` だけ。
  main へのpush、強制push、ファイル・ブランチの削除、他の場所の変更はしない。
- 確かめられる話題がない日は作り話で埋めず、その日を空けて確認のときに伝える。

## 土曜: 翌週7本の準備（まだ push しない）

1. 準備
   ```bash
   cd /home/claude && rm -rf tlb-main tlb-blog
   git clone --depth 1 https://github.com/oosaka0123-sudo/chat-homepage tlb-main
   git clone --depth 1 --branch tohoku-local-blog https://github.com/oosaka0123-sudo/chat-homepage tlb-blog
   mkdir -p /mnt/project-files/tohoku-blog/drafts/week-MMDD
   ```
2. 日曜〜土曜の各日について `python3 -E tlb-main/ops/tohoku-local-blog/localblog.py plan --dir=tlb-blog/content/local-blog/posts --today=その日`
   を出し、`first_choice` の地域とカテゴリから始める（同じ週で地域が重ならないように、`area_fallback_order` で調整）。
3. 取材と確認: 各日の話題をWeb検索で探し、使う出典ページを1つずつ開いて、日付・曜日・時間・料金・場所・名称を全部照合する。年度が今年か確かめる。
   `recent_posts_45_days` の題名と `source_urls_used_45_days` の出典は使わない。
4. 執筆: 次の形のJSONを `/mnt/project-files/tohoku-blog/drafts/week-MMDD/YYYY-MM-DD-slug.json` に書く。
   ```json
   {
     "schema_version": "tohoku-local-blog-post-v1",
     "date": "YYYY-MM-DD",
     "slug": "english-words-with-hyphens",
     "area": "（config.json の areas のキー）",
     "category": "event | gourmet | town | season | culture | ocean",
     "title": "8〜60文字",
     "description": "40〜140文字。一覧と共有に出る要約",
     "lead": "40〜300文字。記事の書き出し",
     "facts": [{"label": "期間", "value": "出典どおりの値"}],
     "sections": [{"heading": "見出し", "paragraphs": ["20〜420文字の段落"]}],
     "sources": [{"title": "ページ名", "publisher": "発行元", "url": "https://...", "checked": "YYYY-MM-DD（確かめた日。記事の日付の9日前まで）"}],
     "art": {"scene": "dawn | day | sunset | night"}
   }
   ```
   - 見出しは2〜6個。リードと本文の合計は800〜1800文字が目安（検査は600〜4000）。本文にURL・HTMLは書かない。
   - 地域タグ（三陸・南部／宮城／福島・いわき／日本海）は `area` から自動で付く。東北全体の話題だけ `tohoku`（地域タグは「東北全域」）。
   - 1週間で4つの地域がそろうように散らす（地点ページ・ガイドページの「関連記事」は同じ地域の記事だけを出すので、どの地域も空にならないように）。
   - `art.scene` は絵の時間帯（無ければ本文の最初の時刻、それも無ければ昼）。
5. 検査（7本まとめて）
   ```bash
   cp /mnt/project-files/tohoku-blog/drafts/week-MMDD/*.json tlb-blog/content/local-blog/posts/
   cd tlb-main
   python3 -E ops/tohoku-local-blog/localblog.py validate --dir=../tlb-blog/content/local-blog/posts --batch \
     $(for f in /mnt/project-files/tohoku-blog/drafts/week-MMDD/*.json; do echo "--new=../tlb-blog/content/local-blog/posts/$(basename "$f")"; done)
   ```
   `LOCAL_BLOG_OK` が出るまで直す（まだ commit も push もしない）。
6. 全文を `/mnt/project-files/tohoku-blog/drafts/week-MMDD/7本の全文.md` にまとめ、タスクで1回だけ質問する:
   日付・題名・場所の一覧、画像代（7枚で約21円）、確かめきれなかった点。

## まこの「はい」のあと

7. push（予約）
   ```bash
   cd tlb-blog
   git add content/local-blog/posts/*.json
   git commit -m "local-blog: week of YYYY-MM-DD (7 posts, approved by まこ)"
   git push origin tohoku-local-blog
   ```
   各記事は日付の05:00 JST まで本番に出ない。
8. 画像（有料）: `gh api -X POST repos/oosaka0123-sudo/chat-homepage/actions/workflows/tohoku-local-blog.yml/dispatches -f ref=main -f "inputs[batch_posts]=ID1,ID2,..."`
   で「はい」をもらった記事IDだけを渡す。ledger.json に記事ごとの予約が残るので、同じ記事で二重に払うことはない。
9. 実行が success か確かめる（`gh api "repos/oosaka0123-sudo/chat-homepage/actions/workflows/tohoku-local-blog.yml/runs?per_page=3"`）。

## 毎朝: 予約記事の本番確認

1. 05:01 の定時実行（と毎時53分の同期）が success か確かめる。動いていなければ
   `gh api -X POST repos/oosaka0123-sudo/chat-homepage/actions/workflows/tohoku-local-blog.yml/dispatches -f ref=main` で起動する（「はい」済みの記事を出すだけ）。
2. `https://tohoku.rss7.net/local-blog/` と今日の記事を、ブラウザでスマホ幅（幅500px）で開き、一覧の先頭に今日の記事があること、記事が開けること、
   画像・サイト共通のヘッダー・フッターが出ることを確かめる。地点ページ（例: /spots/yotsukura/）のメニューに「地域ブログ」があり、フッターの手前に同じ地域の「関連記事」が出るかも見る。
3. 成功した日は報告しない（タスクの記録だけ）。出ていない・壊れている日だけ、理由と次にすることを短く報告する。

## 過去の記事の誤りに気づいたら

`tohoku-local-blog` 上の該当JSONを正しい内容に書き直し、確認日（`checked`）を更新して push する。削除はしない。
出したくない記事はまこに伝え、`ops/tohoku-local-blog/config.json` の `blocked_slugs` に入れるPRを作る
（記事ページを本番から消すのは削除なので、まこの承認を得てから）。
