# Kanto regional LINE release candidate (offline only)

Pages run 48053608125 (commit 9cbe605dd93d109e069b8f316d6729d387e94e57) generated the approved regional links in seven locations. Lolipop's selective sync does not copy that fragment. This tool has no network, deploy, secrets or scheduler; it generates a new local file only.

Download the github-pages artifact into a scratch directory, extract its tar, and save fresh live HTML into <slug>.live (separate files, no edits). With Node 22+:
    node .github/scripts/kanto_line_candidate_test.mjs <scratch-dir>
    node .github/scripts/kanto_line_candidate.mjs <slug> <live-file> <artifact-file> <new-output>

Tests verify exact fragment-only bytes, idempotence, route rejection, malformed anchors, unexpected existing links and tampered artifact. If production changes before publication, take fresh snapshots and test again. No whole-site deploy: a future release must separately authorize exactly the seven outputs, with exact pre-transfer hash comparison, backup/restore and live verification. Ibaraki, homepage, data and automated jobs are excluded.
