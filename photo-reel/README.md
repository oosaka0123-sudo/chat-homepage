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

## Contact form

- Backend: `site/form/contact.php` (from 受注・業務部 `ops/form/`), settings in `site/form/config.sample.php`.
- The page keeps the form paused in the repository. The deploy opens it and writes `form/config.php` only when the
  repository secret `PHOTO_REEL_FORM_TO` (receiving address) is set. The address is never committed or shown on the page.
- Optional secrets `PHOTO_REEL_TURNSTILE_SITE_KEY` / `PHOTO_REEL_TURNSTILE_SECRET` turn on Cloudflare Turnstile and the auto-reply.
- Spam limits while Turnstile is off: hidden honeypot field, at least 4 s between opening and sending, signed token,
  page origin check, Japanese text required, at most 3 URLs, 3 sends per 10 min / 10 per day per person, 60 per day overall, no auto-reply.
- Mail shows From `info@photo-reel.rss7.net`, envelope sender `info@rss7.net` (rss7.net has the Lolipop SPF; photo-reel.rss7.net has none), customer address in Reply-To.
- `form/data/` (inquiry CSV, rate limits) and `form/config.php` live only on the server and are left out of deploy backups.
- After setting the secret and deploying, run the workflow "PHOTO REEL form test send" once to send a test inquiry.
