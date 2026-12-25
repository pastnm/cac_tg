# cac_tg

The monitor checks App Store versions and prices at minutes 10 and 40 of each hour.
Edit apps and Telegram message templates in `Library/Preferences/com.nan.cac.js`.
The existing Actions secrets are named `_TOKEN` and `_CHAP_ID`.

- Run `python3 -m unittest -v` for offline tests and `DRY_RUN=1 python3 monitor.py`
  for a local preview. The monitor uses Python 3 and curl.
- Select **preview** under Run workflow to check the live sources, bot identity
  and destination without sending a message or saving changes.
- Regular runs save notified changes after Telegram confirms delivery. Ten
  consecutive 404 responses are required for a removal alert. A failed lookup
  leaves the last valid app data intact. A delivery failure or zero successful
  checks fails the run.
- The daily cleanup only prunes completed monitor runs older than seven days.
  Running cleanup manually reports the candidate count without deleting runs.
