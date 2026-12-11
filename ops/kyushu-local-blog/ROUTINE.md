# 九州 地域ブログ 毎日のルーティン手順

毎日 **日本時間 11:15**、このタスクのスレッド（書き込み権限のあるスレッド）がルーティンに起こされ、この手順を上から順に行う。
新しいセッションからは push できない（関東で 403 になった）ので、必ずこのスレッドで動かす。人の確認は待たない。迷ったら「書かない」を選ぶ。
記事は **12:00（日本時間）** に公開される。それより前に push しても 12:00 までは本番に出ない。

## 守ること

- 書いてよいのは、出典ページを自分で開いて本文で確かめた事実だけ。推測・記憶・検索結果の見出しだけで書かない。
- 出典は公式（自治体、観光協会、施設・主催者の公式サイト、県）を最優先。できれば2つ。個人ブログ・まとめサイト・SNSの噂は出典にしない。
- 日時・料金・駐車場などの値は出典ページの値だけ。ページ同士で食い違う値は書かない。
- 波・うねり・ポイントのコンディションは書かない（このブログは波情報ではない。波は /blog/ の予報ブログの役目）。
- 私人の名前、未発表の情報、事件・事故の被害者の詳細、政治的な主張、広告の約束は書かない。
- 出典の文章を丸写ししない。自分の言葉で、短く、サーファー目線（海上がりに寄れる、朝イチの前後など）で。
- 書くのは `oosaka0123-sudo/chat-homepage` の専用ブランチ `kyushu-local-blog` の `content/local-blog/posts/` だけ。
  main へのpush、強制push、ファイル・ブランチの削除、他の場所の変更はしない。画像は GitHub Actions が作るので、ルーティンは画像のAPIを呼ばない。
- 確かめられる話題がない日は記事を出さずに終え、理由を `content/local-blog/skipped/YYYY-MM-DD.md` に1〜3行で残して push する（作り話で埋めない）。

## 手順

1. 準備
   ```bash
   cd /home/claude && rm -rf klb-main klb-blog
   git clone --depth 1 https://github.com/oosaka0123-sudo/chat-homepage klb-main
   git clone --depth 1 --branch kyushu-local-blog https://github.com/oosaka0123-sudo/chat-homepage klb-blog
   cd klb-main
   python3 -E ops/kyushu-local-blog/localblog.py plan --dir=../klb-blog/content/local-blog/posts
   ```
   `already_posted_today` が空でなければ、今日はもう公開済みなので 9. の確認だけ行って終える。

2. 企画（1. 企画部の出力を使う）: `first_choice` の地域とカテゴリから始める。`towns` がその地域の範囲。

3. 取材: その地域×カテゴリで、次のどれかに当たる話題をWeb検索で探す。
   - イベント: 今日から30日以内に開かれる、または開催中のもの
   - 街のニュース・海と環境: 公表から14日以内のもの
   - グルメ・歴史・文化・季節: 公式の情報が今も載っている店・名物・名所・季節の見どころ
   `recent_posts_45_days` の題名と `source_urls_used_45_days` の出典は使わない。
   見つからなければ `category_fallback_order` の順にカテゴリを変え、それでもなければ `area_fallback_order` の順に地域を変える。

4. 確認: 使う出典ページを1つずつ開き（WebFetch など）、記事に書く日付・曜日・時間・料金・場所・名称を全部照合する。年度が今年か確かめる。
   合わないもの、確かめられないもの、出典同士で食い違うものは書かない。

5. 執筆: 次の形のJSONを `../klb-blog/content/local-blog/posts/YYYY-MM-DD-slug.json` に書く（日付は今日のJST、slugは英小文字とハイフン）。
   ```json
   {
     "schema_version": "kyushu-local-blog-post-v1",
     "date": "YYYY-MM-DD",
     "slug": "english-words-with-hyphens",
     "area": "（config.json の areas のキー）",
     "category": "event | gourmet | town | season | culture | ocean",
     "title": "8〜60文字",
     "description": "40〜140文字。一覧と共有に出る要約",
     "lead": "40〜300文字。記事の書き出し",
     "facts": [{"label": "期間", "value": "出典どおりの値"}],
     "sections": [{"heading": "見出し", "paragraphs": ["20〜420文字の段落"]}],
     "sources": [{"title": "ページ名", "publisher": "発行元", "url": "https://...", "checked": "YYYY-MM-DD"}]
   }
   ```
   - 見出しは2〜6個。リードと本文の合計は800〜1800文字が目安（検査は600〜4000）。
   - `facts` は日時・場所・料金など、出典で確かめた要点だけ（最大8、なくてもよい）。
   - 本文にURL・HTMLは書かない。最後の一文は「お出かけ前に公式情報を確認」のような案内でよい。
   - 地域タグ（宮崎市周辺・宮崎県北・宮崎県南・福岡・佐賀・鹿児島）は `area` から自動で付く。話題の場所に一番近い地域を選ぶ（九州全体の話題だけ `kyushu`）。
   - 画像は自動。SVGイラスト（地域の目印＋話題の種類）を元に、GitHub Actions が Gemini で1日1枚だけ作る。失敗したらSVGのまま。
     絵が話題に合わないときだけ `"art": {"scene": "dawn|day|sunset|night", "motif": "lights|food|town|flowers|lanterns|waves|shrine"}` を付ける。

6. 検査
   ```bash
   python3 -E ops/kyushu-local-blog/localblog.py validate --dir=../klb-blog/content/local-blog/posts --new=../klb-blog/content/local-blog/posts/ファイル名.json
   ```
   `LOCAL_BLOG_OK` が出るまで直す。出典と本文をもう一度読み比べ、出典にない事実が残っていないか確かめる。

7. 公開（push）
   ```bash
   cd ../klb-blog
   git add content/local-blog/posts/ファイル名.json
   git commit -m "local-blog: YYYY-MM-DD 地域名 題名"
   git push origin kyushu-local-blog
   ```
   push で `Kyushu local blog content push` が動き、main の `Kyushu local blog`（検査→画像→公開→本番配信）を起動する。
   `gh api "repos/oosaka0123-sudo/chat-homepage/actions/workflows/kyushu-local-blog.yml/runs?per_page=3"` で success を確かめる。
   失敗していたら原因を直し、同じブランチに追加のコミットで push する。

8. 12:00 を過ぎたら、`Kyushu local blog` の 12:01 の定時実行が success か確かめる。動いていなければ
   `gh api -X POST repos/oosaka0123-sudo/chat-homepage/actions/workflows/kyushu-local-blog.yml/dispatches -f ref=main` で起動する。

9. 本番確認: `https://kyushu.rss7.net/local-blog/` と記事のURLを、ブラウザでスマホ幅（幅500px）で開き、
   一覧の先頭に今日の記事が出ていること、記事が開けること、画像が出ることを確かめる。確かめてから「公開した」とする。

10. 報告: 成功した日は報告しない（タスクの記録だけ）。失敗した日、見送った日だけ、理由と次にすることを短く報告する。

## 過去の記事の誤りに気づいたら

`kyushu-local-blog` 上の該当JSONを正しい内容に書き直し、確認日（`checked`）を更新して push する。削除はしない。
出したくない記事はまこに伝え、`ops/kyushu-local-blog/config.json` の `blocked_slugs` に入れるPRを作る
（一覧からは消えるが、記事ページを本番から消すのは削除なので、まこの承認を得てから）。
