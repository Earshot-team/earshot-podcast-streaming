# Results: success criteria S1–S10

Measured results for the success criteria in `CONTEXT.md` §14 (owner: M6, tracker M6-07). This is the source for the Results slide.

**How it's updated:** `make acceptance STAGE=prod` runs every check in `tests/acceptance/` and rewrites the matching rows below (`ONLY=S1,S10` runs some of them).
- Only `prod` results are written here. Other stages print results without changing this file.
- PASS, FAIL and ERROR replace a row. NOT IMPLEMENTED never does, so a result you recorded by hand stays.
- Raw numbers for every run are saved in `tests/acceptance/output/` (not committed).

For anything checked by hand (the browser walkthrough, the alert email's arrival time, the semester cost), edit the row directly and add evidence below.

<!-- results:start -->
| # | Criterion | Target | Owner | Status | Measured | Last run (UTC) |
|---|---|---|---|---|---|---|
| S1 | End-to-end user flow | New user: sign up → log in → browse → play → pause → resume | M1 | PASS | 5/5 users passed browse → play → pause → resume → Continue Listening via the API (resume visible within 2.0 s); browser walkthrough: see S1 notes | 2026-11-29 05:57 (prod) |
| S2 | Resume freshness and accuracy | Visible in API < 5 s after pause (p95 of 20 trials); resume within ±2 s | M4 + M1 | PASS | p95 625.2 ms; 0/20 positions outside ±2 s | 2026-11-29 01:25 (prod) |
| S3 | Bad-input correctness | 10k shuffled events with 10 % duplicates → 0 wrong positions, 0 double counts | M4 | PASS | 0 wrong progress positions and 0 double-counted plays from 10000 events | 2026-11-28 23:14 (prod) |
| S4 | Throughput, no loss | 500 events/s for 10 min; accepted = processed = stored (Athena distinct count) | M3 + M6 | PASS | 500 ev/s for 600 s; accepted 300,000, stored 300,000 (0 lost); queues drained | 2026-11-29 03:59 (prod) |
| S5 | Hot vs cold agreement | DynamoDB trending vs Athena distinct plays within 1 % | M5 | PASS | 2026-11-29: hot 20,379 vs cold 20,379 (0.0 %), 0 of 888 episodes off | 2026-11-29 06:25 (prod) |
| S6 | API performance | /home p95 < 500 ms at 50 concurrent users, < 1 % errors (Locust from EC2) | M6 + M2 | PASS | p95 100 ms, errors 0.00 % (0/9381 requests); 50 users, 5 min, about 31 req/s, median 86 ms | 2026-11-29 01:53 (prod) |
| S7 | Personalization coverage | 100 % of sampled users with ≥ 3 plays get a personalized row; new users get the fallback; never empty | M5 | PASS | 100/100 personalized, 20/20 fallback, 0 empty (re-run after the QoE change; first pass 04:02) | 2026-11-29 05:59 (prod) |
| S8 | Graceful degradation | recs_enabled=false and recs_fault_injection=true → /home 0 × 5xx, degraded:true | M2 | PASS | 0 × 5xx, 20/20 degraded:true | 2026-11-28 23:14 (prod) |
| S9 | Quality alerting | Buffer storm in one region → SNS email < 2 min | M4 + M3 | PASS | QoEAlertsSent increased by 1.0 in 41.0 s with QOE_THRESHOLD = 100 (200 buffers in us-west) | 2026-11-29 05:57 (prod) |
| S10 | Cost and automation | Semester < $30; pipeline-up < 10 min; full deploy from scratch < 25 min; after pipeline-down, 0 hourly-billed resources | M6 | PASS | 0 hourly-billed resources after pipeline-down; semester ≈ $3.4, pipeline-up 3 min 11 s, full deploy 8 min 49 s (S10 notes) | 2026-11-28 23:17 (prod) |
<!-- results:end -->

## S10 notes (recorded by hand)

| Measurement | Target | Measured | Date | How |
|---|---|---|---|---|
| Semester cost of the shared `prod` account | < $30 | about $3.4 so far: Sep ≈ $0.8, Oct $0.46, Nov $2.11 month to date (forecast $2.15); budget OK | 2026-11-28 | Billing console → Bills, month to date (add the months up) |
| `make pipeline-up STAGE=prod` | < 10 min | 3 min 11 s | 2026-11-29 | Time the command |
| Full deploy from scratch: `deploy-base`, `seed`, `pipeline-up` on a new stage | < 25 min | 8 min 49 s (deploy-base 5 min 18 s, seed, pipeline-up 3 min 6 s), new stage `shreevatsa`, destroyed after | 2026-11-30 | Time the three commands |

## S1 notes (browser walkthrough, recorded by hand)

`make acceptance STAGE=prod ONLY=S1` covers browse → play → pause → resume → Continue Listening through the API for 5 new users (pipeline up). The browser part is checked by hand on the prod CloudFront site with 5 new accounts (M1):

| # | Sign up (email code) | Log in | Browse (Home, a genre, a show) | Play | Pause, reload, "Resumed at…" | Continue Listening shows it | Live Trending counts the play | Log out |
|---|---|---|---|---|---|---|---|---|
| 1 (M6, Nov 29) | ✅ (existing account) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | |
| 2 (M6 for M1, Nov 29) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 3 (M6 for M1, Nov 29) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 4 (M6 for M1, Nov 29) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 5 (M6 for M1, Nov 29) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |

## Evidence

Screenshots, charts and links for the slides, e.g. the S4/S6 load and latency charts and the S9 alert email.

- **I12 (catalog IDs in every account), Nov 25, M2:** `make seed STAGE=prod` wrote 1,007 items (48 shows, 958 episodes, `FEATURED` with 20) to `earshot-prod-main`, the same as in stage `sankha`. A count scan returns 1,007, and the GSI1 query for `GENRE#true-crime` returns the shows in the same order as `contracts/samples/shows.json`.
- **G1 thin slice (I1, I5, I6), Nov 28, M6:** after `deploy-base` and `pipeline-up` in `prod` from `main`, one `pause` event for `sim-g1test` (episode `62891327220`, position 123) sent with `curl` as sim-bot to `POST /events` returned `{"accepted":1,"rejected":[]}`. **I5:** the progress item `USER#sim-g1test` / `PROG#62891327220` appeared with `position_sec` 123 (`updated_at` 24.9 s after `client_ts`, see S2). **I6:** Athena (`earshot-prod` workgroup) found that `event_id` once in `events` for `dt='2026-11-28'`. **I1:** signing up and logging in on the CloudFront site worked, and the home page loaded shows from the prod API.
- **S2 (FAIL), Nov 28:** trial 1 of 20 timed out at 10 s. Matches M4's stage `josh` runs (PR #66): the processor is invoked 20-22 s after ingest accepts the event. The position written was correct. A re-run at 23:25 doesn't count, because it ran after `pipeline-down`.
- **S9 email, Nov 28:** the S9 buffer storm (us-west) produced the QoE email `{"region":"us-west","minute":"202611282313","buffers":30,"threshold":30}`, received at 23:13 UTC, in the same minute as the alert window. Earlier QoE emails at 23:07 UTC (us-east, us-west, eu-west) came from buffer events in the earlier test traffic.
- **Hot queue alarm (M6-05), Nov 28:** `earshot-prod-hot-queue-age` went to ALARM at 23:10 UTC (oldest message 82 s at 23:04, threshold 60 s) and the ops email arrived. This also shows where S2's delay is: messages wait in the hot queue before the processor picks them up.
- **S2 (PASS), Nov 29:** after M4-07 (#73: hot trigger batch size 10, no batching window), S2 passed in `prod`: p95 625 ms over 20 trials, every position within ±2 s. A first run at 00:46 still failed because the pipeline had been deployed from a copy of `main` without #73 (the trigger still showed batch 100, window 1 s, and the event took 25.7 s); after pulling and redeploying, the trigger showed 10 / 0 and S2 passed.
- **S6 (PASS), Nov 29:** Locust from the simulator instance (`tests/load/locustfile.py`), 50 users as random sim users, `GET /home` for 5 min: 9,381 requests, 0 failures, median 86 ms, p95 100 ms, max 1.5 s, about 31 req/s.
- **Hot queue alarm again, Nov 29:** right after `pipeline-up` at 00:33 UTC, `earshot-prod-hot-queue-age` went to ALARM (oldest message 4,338 s) and emailed ops. The message was the S2 re-run event sent at 23:25 UTC while the pipeline was down; it waited in the queue as designed and was processed once the trigger was back.
- **S4 (PASS), Nov 29:** `python -m simulator run --stage prod --users 2000 --rate 500 --duration 600 --seed 42` on the simulator instance: 300,000 events in 600 s (500.0 ev/s), 12,000 requests, 0 rejects, 0 retries. `make acceptance ONLY=S4` (with `S4_RUN_REPORT`): both queues drained, DLQs empty, Athena distinct `event_id` = 300,000. An earlier run from Codespaces only reached 251 ev/s (client-side `NETWORK_ERROR` stalls; ingest had 0 throttles, 0 errors, max 3 s) but still stored exactly what was accepted (158,625), so run S4 from the instance.
- **Open issue (QoE threshold), Nov 29:** at 500 ev/s normal traffic every region passes 30 buffers a minute, so the QoE alert fired every minute in every region during S4 (about 70 emails, no storm). `QOE_THRESHOLD` (CONTEXT §8.2, default 30) needs to sit above the normal-load buffer rate and below the buffer storm's 180 a minute; M4 is checking.
- **I8 (processor → SNS → email), Nov 28:** the S9 storm's QoE alert reached the inbox at 23:13 UTC (see S9).
- **I10 (SSM flags → API), Nov 28:** S8 set `recs_enabled=false` and `recs_fault_injection=true`; `/home` answered 20/20 with `degraded:true` and no 5xx, then the flags went back.
- **I11 (all functions → CloudWatch), Nov 29:** the `earshot-prod` dashboard for 03:30–03:45 UTC (the S4 run from EC2) shows API requests peaking at about 6,000 per 5 min (≈ 20 req/s, the simulator's 25-event batches), 0 API 5xx, API p95 latency 46–61 ms, 0 Lambda errors and 0 throttles, and duration lines for api, ingest, processor and archiver. All 5 base alarms OK. Screenshot kept for the slides.
- **G2 browser check, Nov 29 (M6, pipeline up):** on the prod CloudFront site: Home shows rows incl. Trending Now (I2); a genre and a show list episodes; playing ~30 s then pausing sends events (I3); after a refresh, Continue Listening shows the episode and resumes at the paused position (I7); Live Trending loads and updates; the Settings region picker works. Together with S1's API flow this covers FR-01 to FR-09.
- **I9 (Step Functions → DynamoDB → /home), Nov 29:** S7 ran the recs job, then `/home` returned a personalized row for 100/100 eligible users and `popular_fallback` for 20/20 new ones.
- **S9 with QOE_THRESHOLD = 100, Nov 29 05:57 UTC:** after `deploy-base` from `main` (processor env `QOE_THRESHOLD` = 100) S9 sent 200 buffers in us-west and `QoEAlertsSent` rose by 1 within 41 s.
- **S5 (PASS), Nov 29 06:25 UTC:** `S5_DATE=2026-11-29 make acceptance STAGE=prod ONLY=S5` (queues already drained): DynamoDB `TREND#2026-11-29` counters and Athena distinct plays (`athena/reconcile_trending.sql`) both total 20,379 plays, and all 888 episodes match exactly. The day includes the 300,000-event S4 run.
- **S10 full deploy, Nov 30:** `time (make deploy-base && make seed && make pipeline-up)` on a brand-new stage `shreevatsa` in the shared account took 8 min 49 s; then `make destroy-all STAGE=shreevatsa` and the cost check was clean.
- **S1 browser walkthrough rows 2–5, Nov 29 (M6 for M1):** 4 new accounts on the prod site: sign up with the email code, log in, browse, play, pause and reload (resumed), Continue Listening, Live Trending counts the play, recommendations after the recs run, log out. All worked.
- **Buffer-storm mode (M3-08), Nov 30:** `python -m simulator run --stage prod --users 200 --rate 50 --duration 120 --mode buffer-storm --storm-region eu-west` (00:56:29 UTC): 358 storm buffers (≈ 180/min) on top of normal traffic; exactly one QoE email, `{"region":"eu-west","minute":"202611300057","buffers":100,"threshold":100}`, arrived at 00:57 UTC, about 1 minute after the storm started. No other region alerted.
- **Live traffic for the demo video, Nov 30:** `simulator run --users 500 --rate 100 --duration 180`: 18,000 events at 100.0 ev/s, all accepted, 0 retries.
- **G5 backup videos, Nov 30 (M6):** one recording per demo segment, kept outside the repo for the team: (1) play, refresh and resume from Continue Listening; (2) a 100 ev/s simulator burst with Live Trending and the `earshot-prod` dashboard; (3) an Athena query on the lake; (4) recs off and fault injection on, Home still loading without the personalized row (flags reset after).
