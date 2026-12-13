# PHOTO REEL（photo-reel.rss7.net）

写真を数枚用意するだけで、商品の魅力が伝わるショート動画を制作するサービスのサイトです。

## フォルダ
- `site/` 公開ルート。中身がそのまま https://photo-reel.rss7.net/ になります（ロリポップ `/photo-reel`）。
- `site/media/samples/` Web用に書き出したサンプル動画（mp4 H.264・縦9:16・4MB以下）と poster 画像。
- `tools/` 検査スクリプト。

## 公開の流れ
1. 作業ブランチで変更して PR を出す（main へ直接 push しない）。
2. `PHOTO REEL checks` が自動で走る: HTML検証 / リンク切れ / スマホ幅 320〜430px / Lighthouse モバイル / 動画の容量・形式。
3. まこの承認でマージ → `Deploy PHOTO REEL` が `/photo-reel` へアップロードし、`release.txt` で本番の反映を確認。

サーバー上のファイルは消しません（削除は別途承認）。

## 注意
このリポジトリは公開されています。原価・顧客名・営業リスト・メール下書きなどは入れないでください。

## 手元で検査する
```
cd photo-reel/tools
npm ci
npx playwright install chromium
npm run html && npm run static && npm run mobile && npm run lighthouse
```
