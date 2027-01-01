#!/usr/bin/env bash
# 九州の波予報の「起こし役」。GitHub の定期実行が間引かれるため、
# 30分ごとに既存の kyushu-hourly.yml を起動する。予報の取得・公開はここでは行わない。
set -uo pipefail
ROUNDS="${ROUNDS:-11}"        # 11回 × 30分 = 5時間30分（ジョブ上限6時間の内側）
INTERVAL="${INTERVAL:-1800}"
TARGET=kyushu-hourly.yml

recent_run() {
  local since
  since=$(date -u -d '20 minutes ago' +%Y-%m-%dT%H:%M:%SZ)
  gh api "repos/$GITHUB_REPOSITORY/actions/workflows/$TARGET/runs?branch=main&per_page=10" \
    --jq "[.workflow_runs[] | select(.event != \"pull_request\" and .created_at >= \"$since\")] | length"
}

for ((i = 1; i <= ROUNDS; i++)); do
  count=$(recent_run) || count=0
  if [ "$count" = 0 ]; then
    gh workflow run "$TARGET" --ref main || echo "::warning::起動に失敗（次の回で再試行）"
  else
    echo "直近20分に実行あり。起動しない"
  fi
  sleep "$INTERVAL"
done
