#!/usr/bin/env bash
# gh を偽物に差し替え、起動の要否だけを確かめる（通信しない）。
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d)
cat > "$tmp/gh" <<'STUB'
#!/usr/bin/env bash
if [ "$1" = api ]; then [ "$FAKE" = error ] && exit 1; echo "$FAKE"; else echo "$*" >> "$LOG"; fi
STUB
chmod +x "$tmp/gh"
for case in "0 2" "1 0" "error 2"; do
  set -- $case
  : > "$tmp/log"
  PATH="$tmp:$PATH" FAKE="$1" LOG="$tmp/log" GITHUB_REPOSITORY=o/r ROUNDS=2 INTERVAL=0 bash keeper.sh >/dev/null
  got=$(grep -c 'workflow run kyushu-hourly.yml --ref main' "$tmp/log" || true)
  [ "$got" = "$2" ] || { echo "FAIL recent=$1 expected=$2 got=$got"; exit 1; }
done
echo "PASS keeper"
