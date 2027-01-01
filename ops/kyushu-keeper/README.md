# 九州の波予報の起こし役

GitHub の定期実行（`kyushu-hourly.yml` は20分ごと指定）が数時間おきにしか動かないため、
このジョブが30分ごとに `workflow_dispatch` で起動する。約5時間30分で次の起こし役に交代する。

- FTPの認証情報は使わない。公開は従来どおり `kyushu-hourly.yml` だけが行う。
- 待ち時間もランナーを1台使う（公開リポジトリのため実行時間の課金はない）。
- 止める: Actions 画面で「Kyushu forecast keeper」を Disable し、実行中のジョブをキャンセルする。
