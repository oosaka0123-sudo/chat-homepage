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
題材・記事・時刻は手順書に従って自分で決め、私への確認は不要です。画像もあなたの画像機能で1枚作り、記事と一緒に保存してください。画像を作れない日は記事だけで構いません。公開は GitHub が自動で行います。
有料のAPIは使わないでください。
main への push、強制push、削除、PRの作成はしないでください。
うまくいった日は報告不要です。失敗した日だけ、理由を1〜2文で教えてください。
```

## 費用

記事も画像も Antigravity のプランの範囲で作る。有料の Gemini API は自動では使わない。画像の回数制限に当たった日は SVG のイラストで公開される。

## 止め方

Antigravity の定期実行を一時停止する。push 済みの記事は日付どおりに公開される。

## まだ確かめていないこと（2026-12-28）

- Antigravity の定期実行から専用ブランチへ push できるか。最初の実行で分かる（翌日分が用意済みの日も `--dry-run` で確かめ、だめなら報告する）。
- 定期実行の中で画像機能が使えるか、1日1枚が回数制限に収まるか。使えない日も記事は出る。
- 仕様は https://antigravity.google/docs/remote-agents/ と https://antigravity.google/docs/commands/automation/ による。画面の名前やプランの条件は変わることがある。
