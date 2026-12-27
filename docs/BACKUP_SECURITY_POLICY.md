# Public Backup Security Policy (`chat-homepage`)

本リポジトリは Public リポジトリとして運用されており、沖縄・九州・東北・関東・LP のデプロイおよびバックアップワークフローを管理しています。公開Artifact経由の機密情報漏洩を防ぐため、以下のルールと自動検査を標準化します。

## 禁止事項

1. **本番全量バックアップの公開Artifact化禁止**
   - `/okinawa`・`/kyushu`・`/tohoku`・`/kanto`・`/chat`・`/kansai`・`/nami` 等のサイトルートを対象とした無制限 `lftp mirror` と `actions/upload-artifact` の組み合わせを禁止します。
2. **危険ファイル・秘密情報の平文アップロード禁止**
   - `.php` / `.env` / `.htaccess` / `.sql` / `.log` / `.bak` / `.key` / `.pem` および `admin/`・`secret/`・`config.php`・`users.php`・`line/webhook.php` 等を平文のまま Artifact へ保存することを禁止します。
3. **暗号化キー未設定時のFail-Closed原則**
   - 要保護ファイルのバックアップが必要な本番変更ワークフローで暗号化キー（32文字以上）が未設定の場合は、アップロードのスキップではなく本番変更ごと停止（`exit 1`）します。

## 必須ガードレール

- **CI自動監査**（`.github/workflows/security-backup-guardrails.yml`）
  - PR・`main` push 時に読み取り専用（`permissions: contents: read`）で `scripts/test_backup_guardrails.py` および `scripts/check_public_backup_guardrails.py` を自動実行します。
- **アップロード前検査**（`scripts/backup_artifact_guard.py check-dir`）
  - 定期自動更新ワークフロー（`okinawa-local-blog.yml` / `kyushu-local-blog.yml` / `tohoku-local-blog.yml` / `kyushu-surf-magazine.yml`）の `actions/upload-artifact` 直前に組み込み済みです。
- **バックアップの暗号化**（`scripts/backup_artifact_guard.py encrypt-backup` / `decrypt-backup`）
  - 要保護ファイルの退避が必要な場合は AES-256 GPG 暗号化＋復号検証を行い、`.tar.gpg` のみをアップロードします。
