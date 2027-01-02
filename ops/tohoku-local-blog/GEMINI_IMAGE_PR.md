# 東北サーファーKS 地域ブログ｜Gemini 画像生成・差し替え PR 運用ガイド

GitHub Actions Secrets に登録済みの `GEMINI_API_KEY` を安全に使い、**1回につき1枚限定・自動再試行なし・既存画像を保持したまま PR 作成**で画像を生成・差し替えするための専用ワークフローです。

- 対象リポジトリ: `oosaka0123-sudo/chat-homepage`
- 専用ワークフロー: `.github/workflows/tohoku-local-blog-image-pr.yml`
- スクリプト: `ops/tohoku-local-blog/image_pr.py`（既存 `image.py` の WebP 変換・軽量化・検証ロジックを流用）
- 既存自動更新（`tohoku-local-blog.yml`）への影響: **なし**（本ワークフローは `workflow_dispatch` 専用で、PR がマージされるまで `tohoku-local-blog` ブランチも本番も変更しません）

## モデルと概算料金（Paid Tier・1K 出力）

| モデル | 状態 | 1K画像 概算料金（Standard） | 無料枠（API） |
|---|---|---|---|
| `gemini-nano-banana-3`（推奨） | 最新 GA（2026-12） | 約 \$0.0336 / 枚（約5円） | なし（Paid Tier 必須） |
| `gemini-nano-banana-2.1` | 安定 GA（2026-10） | 約 \$0.0336 / 枚（約5円） | なし（Paid Tier 必須） |
| `gemini-2.5-flash-image` | 現行互換（**2027-03-15 廃止予定**） | 約 \$0.039 / 枚（約6円） | なし（Paid Tier 必須） |

- ※ **Google AI Pro の月 \$10 特典**は Google Cloud / Gemini API 向けのプロモーションクレジットであり、API 無料枠とは別物です（AI Studio で Paid Tier 課金アカウントを紐付けたうえで適用されます）。

## 起動方法

### 1. Antigravity から起動（オーナー承認後）
```bash
gh workflow run tohoku-local-blog-image-pr.yml \
  -R oosaka0123-sudo/chat-homepage \
  --ref main \
  -f post_id=2026-12-26-iwaki-winter-museums \
  -f model=gemini-nano-banana-3 \
  -f use_model_ref=true \
  -f prompt="冬のいわき海岸沿いを散策する笑顔の女性、明るい自然光、セミリアル調" \
  -f confirm_paid_api=yes
```

### 2. スマホの GitHub アプリ／ブラウザから起動
1. `oosaka0123-sudo/chat-homepage` → **Actions** → **Tohoku local blog image PR (single)** を開く
2. **Run workflow**（Branch: `main`）をタップ
3. `post_id`・（必要なら `prompt` / `use_model_ref`）・`model` を入力し、`confirm_paid_api` を **`yes`** にして実行
4. 自動作成された PR（`base: tohoku-local-blog`）の **Files changed** で新旧画像を比較し、問題なければマージ

## セキュリティ・課金ガード
- `GEMINI_API_KEY` は `x-goog-api-key` ヘッダーのみで使用し、ログ・PR本文・Artifact には一切出力しません。
- `confirm_paid_api` が `yes` でない場合は API を呼ばず即終了します。
- 1回1枚限定・自動再試行禁止（HTTP 429/503/500 や破損時も再実行しません）。
- 生成失敗時はコミット・push・PR 作成を行わず、既存画像をそのまま維持します。
- 関西サーファーKS（`oosaka0123-sudo/kansai-surfer-ks`）とはリポジトリが独立しているため、Secrets は各リポジトリで完結させつつ、同一の単発PRワークフロー仕様を共通テンプレートとして横展開できます。
