# #21 Send three digests a day with more items each

Agent: claude
Date: 2026-12-29

- Did: added `pulse digest --slot morning|afternoon|night`; the file is `<day>-<slot>.md` and the skip check is per slot. Default size is 20 with slots 8 HN, 6 arXiv, 6 RSS.
- Files: src/pulse/digest.py, src/pulse/cli.py, tests/test_digest.py
- Tests: added slot file name, per-slot skip, and no-repeat-across-slots tests.
- Why: `--slot` is optional and without it the file stays `<day>.md`, so the current workflow keeps working until the owner adds the schedules and passes `--slot`. Repeats are already prevented by `sent_at`.
- Next: owner adds the 04:00, 10:00, 16:00 UTC schedules to `digest.yml` and passes `--slot` for each.
