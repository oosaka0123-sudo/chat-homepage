# 東北 地域ブログをアンチグラビティで始める

対象は https://tohoku.rss7.net/local-blog/ だけ。/articles/（Gemini の専門記事）と波予報の仕組みは対象外。

## 必要なもの

- Antigravity の定期実行（Automations）。クラウドで動かす場合は Google AI Pro / Ultra などの対象プランが要る。
  パソコンのアプリに置く定期実行もあるが、その時間にパソコンが動いている必要がある。
- GitHub 連携で `oosaka0123-sudo/chat-homepage` を付ける。FTP のパスワードや API キーは渡さない。

## 始め方

1. この手順書が main に入ったあと、下の文をそのまま Antigravity に貼る。
2. できた定期実行をオンにする（登録直後は一時停止）。

```
/automation 毎日20:00（日本時間）に次を実行する定期実行を作ってください。

oosaka0123-sudo/chat-homepage の main にある ops/tohoku-local-blog/ROUTINE.md を読み、そのとおりに東北サーファーKSの地域ブログの翌日分を1本作り、専用ブランチ tohoku-local-blog に push してください。
題材・記事・時刻は手順書に従って自分で決め、私への確認は不要です。画像と公開は GitHub が自動で行います。
main への push、強制push、削除、PRの作成はしないでください。
うまくいった日は報告不要です。失敗した日だけ、理由を1〜2文で教えてください。
```

## 費用

画像は1枚およそ3円、1日1枚までなので、1か月でおよそ90円（Gemini API、chat-homepage の `GEMINI_API_KEY`）。Antigravity のプラン代は別。

## 止め方

Antigravity の定期実行を一時停止する。push 済みの記事は日付どおりに公開される。

## まだ確かめていないこと（2026-12-28）

- Antigravity の定期実行から専用ブランチへ push できるか。最初の実行で分かる（翌日分が用意済みの日も `--dry-run` で確かめ、だめなら報告する）。
- 仕様は https://antigravity.google/docs/remote-agents/ と https://antigravity.google/docs/commands/automation/ による。画面の名前やプランの条件は変わることがある。
