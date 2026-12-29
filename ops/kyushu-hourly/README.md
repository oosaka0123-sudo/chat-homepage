# Kyushu forecast refresh supplemental trigger

On 2026-12-29, at 15:56 JST all 15 public files carried the same 14:29 JST generation; the latest observed scheduled run was 11:44 JST. The 14:29 publish succeeded on push (run 52456773674). This indicates a delayed or absent scheduled invocation, not evidence of a point-coordinate or ranking error.

The existing three cron opportunities remain. A scheduled main-branch Kyushu local blog run completing also checks the same public 15-file freshness gate. If the single generation is current and less than 45 minutes old, no weather forecast retrieval or FTP publication is performed. No workflow artifacts or code from the upstream run are used. Only the existing maintenance code and same publication concurrency group are used. PR and non-scheduled upstream events cannot trigger publication.

This is a best-effort additional trigger; GitHub schedule delivery is not guaranteed. A missed schedule across both workflows can still leave the forecast stale. The UI ranking holds after 1 hour. A separate independent watchdog would require an approved operational route. Verify actual scheduled runs and actual timestamps after merge, rather than calling the schedule fixed merely because a push refresh succeeds.
