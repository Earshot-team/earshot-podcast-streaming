# Earshot — Project Context (Single Source of Truth)

> **This is a living document.** Anyone on the team (or their AI agent) updates it through a PR whenever a decision or contract changes. Rules: §12. History: §15 Changelog.
>
> **How to use it:**
> - **AI agent with repo access (Claude, Kiro, Copilot, …):** the agent reads `AGENTS.md`, which points here and to `TRACKER.md`. Start a session with: `I am M<#>. Work on task <ID> from TRACKER.md.`
> - **Chat-only AI:** paste this whole file, the relevant rows of `TRACKER.md`, and the same one-line instruction.
>
> If an AI suggestion contradicts this file, this file wins. If the file itself is wrong, fix it in a PR. Don't let the AI work around it.
>
> **Contract status:** `FROZEN` (G0-1: all 6 members approved). Only additive changes from now on, through a `contract-change` PR (§12)

---

## 0. Rules for the AI assistant (read first)

1. **Don't change the contracts in §6–§9** (event schema, API, DynamoDB keys, names/SSM params). Code must conform to them. If a change seems needed, stop and tell the user to propose it to the team (§12).
2. **Don't add AWS services** beyond §3. In particular, never use Kinesis Data Streams or Amazon Data Firehose (Free plan accounts can't use them), NAT Gateway, ALB/NLB, RDS/Aurora, ElastiCache, OpenSearch, MSK, Managed Flink, EMR, Glue ETL/Spark jobs, Secrets Manager, KMS customer-managed keys, Route 53 hosted zones, VPC endpoints (interface), or Lambda inside a VPC.
3. **Stay free.** Every design choice must keep cost at about $0 when idle. Anything that costs money while it exists (the EC2 simulator, and the Lambda SQS triggers, which poll even when idle) belongs in the **pipeline** stack only (§5).
4. **Work only in the user's owned paths** (§4). If something outside them is needed, write it as a request to the owning member rather than editing their files.
5. **Lambda code uses only the Python standard library + boto3** (already in the Lambda runtime). No `pip` dependencies in Lambdas, so CDK never needs Docker bundling.
6. **IaC is AWS CDK v2 in Python.** Don't produce Terraform, SAM, Serverless Framework, or console click-ops instructions for anything that should be in code.
7. **Never hard-code** account IDs, regions, ARNs, URLs or secrets. Use the naming rules (§9), environment variables, or SSM parameters.
8. Write **small, readable code** with type hints and docstrings. Log JSON, once per batch or request, not once per event.
9. When unsure, prefer the **simpler** option and say what you assumed.
10. **Keep the docs in sync (agents with repo access):**
    - Before starting, read `TRACKER.md` and check the task's dependencies are `done`.
    - In the **same PR** as your code, update the task's status, PR link and notes in `TRACKER.md`.
    - If you made or changed a decision, add a line to §15 Changelog.
    - If you need something from someone else's area, don't edit their files. Tell your user what's needed and from which member, so they can message that person in the group chat.
11. **Never commit secrets, `.env` files, AWS credentials, or `cdk.out/`.** Never push directly to `main`.

---

## 1. Project summary

**Earshot** is a podcast streaming web app with a real-time data pipeline on AWS (MSML 650 term project, team of 6, Fall 2026).

- Users sign up, log in, browse real podcasts, and play episodes in the browser. **Audio streams directly from the publisher's public URL. We store only metadata and events, never audio.**
- The home page has **Continue Listening** (resume at exact position), **Trending Now** (live play counts), and **Recommended for You** (batch co-listening recommendations), with a **popular-content fallback** so the page is never empty.
- Every playback event (play, pause, seek, buffer, heartbeat, complete) flows through **API Gateway → Lambda → an SNS topic**, which fans out to two SQS queues:
  - **Hot path:** processor Lambda → DynamoDB (seconds) + SNS quality alerts
  - **Cold path:** archiver Lambda → gzipped JSON in S3 → Athena (about a minute)
- **Batch path:** Step Functions runs Athena queries on demand to build recommendations and writes them to DynamoDB.
- An **EC2 listener simulator** generates traffic from thousands of virtual users for testing and the demo.

**Problem we're showing a solution to:** process a continuous stream of small, possibly late, out-of-order or duplicated events so that the live app stays correct within seconds, while also keeping a complete, cheap, queryable history.

---

## 2. Architecture

```
 Browser (React on S3 + CloudFront) ──┐      ┌── EC2 simulator (M3)
   Cognito login → access token (JWT) │      │
                                      ▼      ▼
                      API Gateway HTTP API + JWT authorizer (Cognito)
                         │ GET routes                      │ POST /events
                         ▼                                 ▼
                 Read Lambdas (M2)                Ingest Lambda (M3)
                         │                                 │ one message per request
                         ▼                                 ▼
               DynamoDB single table             SNS events topic (M3)
                 ▲            ▲                    │                │
                 │            │                    ▼                ▼
                 │   Processor Lambda (M4) ◄── hot queue       cold queue
                 │     └─► SNS QoE alerts                           │
                 │                                                  ▼
                 │                                       Archiver Lambda (M5)
                 │                                                  │ gzipped JSON, every ~60 s
                 │                                                  ▼
            Recs writer ◄── Step Functions (M5) ── Athena ◄── S3 lake + Glue table
 CloudWatch dashboard + alarms (M6) · AWS Budgets
```

**Data paths:**
1. **Read:** browser → API → read Lambda → DynamoDB → JSON.
2. **Hot:** browser/simulator → `POST /events` → ingest Lambda → SNS events topic → hot SQS queue → processor Lambda → DynamoDB (progress, trending, QoE windows) → SNS on buffering spikes.
3. **Cold:** SNS events topic → cold SQS queue → archiver Lambda (collects ~60 s of events) → gzipped JSON Lines in `s3://<lake>/events/dt=YYYY-MM-DD/hour=HH/` (by `server_ts`) → Athena.
4. **Batch:** Step Functions → Athena (recs + popular queries) → results CSV in S3 → recs writer Lambda → DynamoDB `RECS` and `POPULAR` items.

---

## 3. Approved tech stack and services

| Area | Choice |
|---|---|
| Region | **us-east-1** (all accounts, all resources) |
| IaC | **AWS CDK v2, Python** (`aws-cdk-lib`), CDK CLI via Node 22+ (Node 20 is end-of-life) |
| Lambda runtime | **Python 3.12, arm64**, stdlib + boto3 only, 256 MB default (512 MB for read API) |
| Frontend | **React + Vite + TypeScript**, `react-oidc-context` / `oidc-client-ts` for Cognito managed login |
| Simulator / load tools | Python 3.11+ on EC2 (Amazon Linux 2023), `httpx` + `boto3` allowed here; **Locust** for load tests |
| Unit tests | `pytest` (+ `moto` allowed in tests only) |
| Repo | One GitHub monorepo, PRs into `main` |

**Approved AWS services (nothing else):** S3, CloudFront, Cognito, API Gateway (HTTP API), Lambda, DynamoDB (on-demand), Glue **Data Catalog only**, Athena, Step Functions (Standard), SNS (standard topics), SQS (standard queues + DLQs), EC2 (t3.micro, default VPC, public subnet), CloudWatch (logs, metrics, 1 dashboard, ≤ 10 alarms), SSM Parameter Store (Standard tier), IAM, AWS Budgets.

**Not available on Free plan accounts** (found by M6-03): Kinesis Data Streams and Amazon Data Firehose. The SNS events topic, the hot and cold SQS queues and the archiver Lambda replace them (§10).

---

## 4. Team, ownership and repo layout

| ID | Role | Owns (paths) |
|---|---|---|
| **M1** | Frontend & Auth | `web/`, `infra/earshot_infra/constructs/auth.py`, `infra/earshot_infra/constructs/web.py` |
| **M2** | API & Catalog | `services/api/`, `scripts/catalog/`, `contracts/samples/catalog.json`, `infra/earshot_infra/constructs/api.py` |
| **M3** | Ingest & Simulator | `services/ingest/`, `simulator/`, `contracts/samples/events.jsonl`, `infra/earshot_infra/constructs/ingest.py` (base), `infra/earshot_infra/constructs/topic.py` (SNS events topic, base), `infra/earshot_infra/constructs/simulator.py` (pipeline) |
| **M4** | Real-time Processing | `services/processor/`, `infra/earshot_infra/constructs/processing.py` (hot queue + DLQ + processor function in base, SQS trigger in pipeline) |
| **M5** | Data Lake & Recommendations | `athena/`, `services/archiver/`, `services/recs_writer/`, `infra/earshot_infra/constructs/lake.py`, `infra/earshot_infra/constructs/archiver.py` (cold queue + DLQ + archiver function in base, SQS trigger in pipeline), `infra/earshot_infra/constructs/recs.py` |
| **M6** | Platform, Monitoring & Testing (integration lead) | `infra/app.py`, `infra/cdk.json`, `infra/requirements.txt`, `infra/earshot_infra/config.py`, `infra/earshot_infra/common.py`, `infra/earshot_infra/stacks/`, `infra/earshot_infra/constructs/core.py`, `infra/earshot_infra/constructs/monitoring.py`, `scripts/` (except `catalog/`), `tests/load/`, `tests/acceptance/`, `Makefile`, `pyproject.toml`, `requirements-dev.txt`, `.github/` |
| **All** | Shared | `contracts/` (change process §12), `services/shared/`, `CONTEXT.md`, `docs/` |

```
earshot/
├── AGENTS.md                   ← instructions for any AI agent (read first)
├── CLAUDE.md                   ← Claude Code entry point → imports AGENTS.md
├── .kiro/steering/earshot.md   ← Kiro entry point → includes CONTEXT.md + TRACKER.md
├── CONTEXT.md                  ← this file (living)
├── TRACKER.md                  ← tasks, status (living)
├── Makefile                    ← deploy/teardown/seed commands (M6); `make help`
├── pyproject.toml              ← pytest + ruff settings (M6)
├── requirements-dev.txt        ← local Python deps: CDK, pytest, boto3, moto (M6)
├── contracts/
│   └── samples/                ← fixtures everyone codes against (list: samples/README.md)
│       ├── catalog.json        ← canonical catalog snapshot (M2)
│       ├── events.jsonl        ← 1,000 sample events (M3)
│       ├── home.json  shows.json  show_detail.json  trending.json  progress.json  (M2)
├── infra/
│   ├── app.py                  ← reads -c stage=..., builds 2 stacks
│   ├── cdk.json  requirements.txt
│   └── earshot_infra/
│       ├── config.py           ← StageConfig: every name + ARN for a stage (wraps shared/names.py)
│       ├── common.py           ← python_function(), log_group(), removal policy, tags
│       ├── stacks/base_stack.py      ← persistent stack (composes constructs)
│       ├── stacks/pipeline_stack.py  ← ephemeral stack (composes constructs)
│       ├── stacks/service_check_stack.py  ← throwaway M6-03 check (`make service-check` only)
│       └── constructs/         ← one file per owner (see table)
├── services/                   ← ALL Lambda code; deployed as one asset dir
│   ├── shared/                 ← names.py (single source for §9 names), http.py, log.py (EMF metrics), validate.py, clock.py
│   ├── api/handler.py          ← routes: home, shows, show_detail, genres, trending, progress, health
│   ├── ingest/handler.py
│   ├── processor/handler.py
│   ├── archiver/handler.py
│   └── recs_writer/handler.py
├── athena/                     ← recs.sql, popular.sql, reconcile_trending.sql, count_events.sql
├── simulator/                  ← python -m simulator ...
├── web/                        ← React app (Vite + TS); `make deploy-base` builds it
├── scripts/
│   ├── catalog/                ← fetch_catalog.py, check_featured.py, seed_catalog.py (`make seed`) (M2)
│   ├── set_flag.py             ← recs feature flags (M2)
│   ├── create_sim_bot.py       ← sim-bot Cognito user + SSM password (M1)
│   ├── account_check.py        ← Lambda/EC2 limits, `make account-check` (M6)
│   └── cost_check.py           ← hourly-billed leftovers, `make cost-check` (M6)
├── tests/
│   ├── unit/                   ← pytest; CI runs these (`make test`)
│   ├── acceptance/             ← S1–S10 checks, one `s<N>_*.py` per criterion; `make acceptance` (M6 + owners)
│   └── load/                   ← Locust `/home` test for S6, run from the simulator EC2 instance (M6)
├── .github/
│   ├── pull_request_template.md
│   └── workflows/              ← ci.yml (lint, test, synth), contract-status.yml (all-member approval to change the contract status)
└── docs/
    ├── BRD.md                  ← business requirements
    ├── topic-summary.md        ← topic summary sent to the instructor (historical)
    ├── results.md              ← measured S1–S10 results
    └── ai-usage.md             ← AI tool citations for the slides
```

**Pattern:**
- Each member owns a **construct** (`constructs/<x>.py`) and its **service code**.
- M6 owns the two thin **stack** files that instantiate every construct. M6-01 committed a stub construct for everyone, so the whole app synthesizes and deploys from day one. Each member then fills in their own construct.
- **Each stub's docstring is its spec:** what it must create, its inputs, and the attributes it **exposes** (e.g. `auth.user_pool`, `ingest.function`). Keep those attribute names; other constructs read them.
- An exposed attribute is `None` until its owner implements it. Consumers check for `None` and skip that wiring until then.
- `core.py` (M6) holds the shared resources: the DynamoDB table, the lake bucket, both SNS topics and the flags parameter.
- Never build a resource name by hand: use `cfg.<name>` / `cfg.<name>_arn` (`config.py`).

Lambdas: create them with **`common.python_function(...)`**. It sets the name (`earshot-<stage>-<name>`), Python 3.12 arm64, the `services/` asset, `STAGE`, and a 7-day log group. Handlers look like `api.handler.main`, `ingest.handler.main`, etc. Every folder has an `__init__.py`.

---

## 5. Environments, stacks and cost rules

**Stages.** Every member deploys into **their own AWS account** with `stage=<firstname>` (e.g. `stage=priya`). The team integration and demo environment is **one shared account** with `stage=prod`. All accounts: us-east-1.

**Shared `prod` account (set up in M6-02):**
- **Access:** every member has an IAM user there in group `earshot-team` (PowerUserAccess, plus permission to manage their own access keys). Power users can deploy with CDK but can't change IAM users or account settings. M6 is the admin and runs `make bootstrap` there (once); power users can't create the IAM roles it needs.
- **Credentials:** a separate AWS CLI profile, `aws configure --profile earshot-prod`. Your default profile stays your own account. Don't store AWS keys as environment variables or Codespaces secrets: some tools use them instead of the profile, and the command hits the wrong account.
- **Every prod command starts with the profile**, e.g. `AWS_PROFILE=earshot-prod make deploy-base STAGE=prod`.

**Prod rules (everyone):**
1. **Deploy prod only from a clean, up-to-date `main`** (`git checkout main && git pull`, nothing uncommitted). A deploy replaces prod with exactly your local code, so a branch missing someone's merged work deletes their resources. Test branches in your own stage.
2. **Post in the group chat** before you deploy prod or run `pipeline-up`/`pipeline-down` on it.
3. **Whoever runs `make pipeline-up STAGE=prod` runs `make pipeline-down STAGE=prod`** when they're done.
4. **Only `STAGE=prod` in the shared account, with one exception.** If your own AWS account can't run Earshot (e.g. it can't use us-east-1), you may deploy **your own stage** there (`STAGE=<your first name>`, never someone else's):
   - Post in the group chat when you create it and when you destroy it.
   - You may deploy it from your branch. Rule 1 only applies to `STAGE=prod`.
   - The usual cost rules apply: `pipeline-down` after every session.
   - When you're done testing, remove it with `AWS_PROFILE=earshot-prod make destroy-all STAGE=<your first name>`. Non-prod stages keep no data, so nothing is left behind.
   - Each extra stage adds its own dashboard, alarms and custom metrics, and the account's CloudWatch free tier covers about one stage. So keep extra stages to the members who need one, and don't leave them up longer than you need.
5. **Nothing by hand in the console.** Everything goes through CDK, so teardown and the cost checks stay reliable. The Makefile refuses `destroy-all` on prod.

**Two stacks per stage:**

| Stack | Name | Lifecycle | Contains |
|---|---|---|---|
| Base | `earshot-<stage>-base` | **Persistent** (about $0 idle) | DynamoDB table, lake bucket, web bucket + CloudFront, Cognito, HTTP API + all API Lambdas incl. ingest, SNS events topic, hot and cold SQS queues + their DLQs, processor and archiver functions (no triggers), recs writer + Step Functions, Glue database + `events` table, Athena workgroup, alert SNS topics, SSM params, dashboard + alarms |
| Pipeline | `earshot-<stage>-pipeline` | **Ephemeral**: deploy for test or demo, destroy after | SQS → processor and SQS → archiver triggers (event source mappings; Lambda polls the queues even when they're empty), EC2 simulator instance (hourly) |

A third stack, `earshot-<stage>-servicecheck` (M6-03), exists only while `make service-check` runs: one tiny resource per service, destroyed right after.

**Hard rules:**
- **Base never references Pipeline objects.** Everything ingest needs (the SNS topic and both queues) is in base, so the API accepts events even while the pipeline is down. They wait in the queues (14-day retention) and are processed once it's back up.
- **Pipeline references Base resources by name/ARN from `cfg`** (e.g. `cfg.function_arn("processor")`, `cfg.hot_queue_arn`, `cfg.cold_queue_arn`), never through CDK props. That means no CloudFormation exports, so base can be updated while pipeline is deployed, and pipeline can be destroyed anytime. IAM that pipeline resources need is granted in base (e.g. the processor's role can consume the hot queue).
- `make pipeline-down STAGE=x` after **every** working session. Nothing hourly-billed may be left running overnight.
- All log groups have **7-day retention**. Removal policy is `DESTROY` for all stages except the `prod` DynamoDB table and lake bucket (`RETAIN`).
- Tags on everything: `project=earshot`, `stage=<stage>`, `owner=<M#>`.
- Custom CloudWatch metrics: **only the 8 listed in §10**, namespace `Earshot`, dimension `Stage` only. No per-user, per-episode or per-region dimensions.
- No Lambda in a VPC. No Elastic IPs. The EC2 instance uses a default-VPC public subnet with **no inbound rules**, accessed through **SSM Session Manager** (no SSH keys).

Commands (owned by M6):
```
make bootstrap            # cdk bootstrap (once per account)
make deploy-base  STAGE=x # builds web/, deploys base stack
make seed         STAGE=x # loads contracts/samples/catalog.json into DynamoDB
make pipeline-up  STAGE=x # deploys pipeline stack
make pipeline-down STAGE=x# destroys pipeline stack
make destroy-all  STAGE=x # everything (dev stages only)
make account-check        # Lambda concurrency and EC2 vCPU limits (read-only)
make service-check STAGE=x# M6-03: deploys one tiny resource per service, then destroys it
```

---

## 6. Contract: Event schema (v1)

One JSON object per playback event. The player and simulator produce it, ingest validates it, and the processor and lake consume it.

| Field | Type | Rules |
|---|---|---|
| `event_id` | string | UUID v4, unique per event (generated by the client) |
| `schema_version` | int | `1` (ingest sets it if missing) |
| `user_id` | string | Set by **ingest** from the token `sub`. Simulator users: must start with `sim-` (see §7.2) |
| `session_id` | string | UUID v4, new for each continuous listening session of one episode |
| `show_id` | string | From the catalog |
| `episode_id` | string | From the catalog |
| `genre` | string | One of §8.3 genres (the show's genre) |
| `event_type` | string | `play` \| `pause` \| `seek` \| `buffer` \| `heartbeat` \| `complete` |
| `position_sec` | int | 0 ≤ x ≤ 86400, playback position **after** the action |
| `duration_sec` | int | > 0, episode length |
| `client_ts` | int | Epoch **milliseconds** when it happened on the client. Must be ≥ 1767225600000 (2026-01-01) and ≤ now + 300000 |
| `server_ts` | int | Epoch ms, **set by ingest** (clients don't send it; ignored if they do) |
| `region` | string | `us-east` \| `us-west` \| `eu-west` \| `ap-south` |
| `device` | string | `web` \| `sim` |

Example:
```json
{"event_id":"8f0c1f9e-6c43-4b5e-9a37-0a6f8a1c2d11","schema_version":1,"user_id":"sim-000042",
 "session_id":"b1d2...","show_id":"920666","episode_id":"16795090","genre":"true-crime",
 "event_type":"pause","position_sec":734,"duration_sec":2810,"client_ts":1793548801000,
 "server_ts":1793548801312,"region":"us-east","device":"web"}
```

**Client emission rules (web player and simulator):**
- `play` when playback starts or resumes; `pause`; `seek` (after the seek completes); `buffer` on the HTML5 `waiting` event; `heartbeat` every **15 s** while playing; `complete` on `ended`.
- Batch up to **25** events per request. Flush every **5 s**, and **immediately** on `pause`, `complete`, and page hide (`fetch(..., {keepalive:true})`).
- Retry only events rejected with reason `THROTTLED` (max 3 times, exponential backoff).

**Semantics the backend guarantees:**
- **Progress:** the event with the greatest `client_ts` wins (out-of-order safe). `completed = (event_type == "complete") or position_sec >= 0.95 * duration_sec`.
- **Trending:** counts **distinct `play` events** (by `event_id`) per UTC date of `server_ts`.
- Duplicates (same `event_id`) are never double-counted in trending or QoE.

---

## 7. Contract: HTTP API

Base URL: `https://<api-id>.execute-api.us-east-1.amazonaws.com` (the `$default` stage, no path prefix). Published to SSM `/earshot/<stage>/api/url` and to the web app's `config.json`.

### 7.1 General
- **Auth:** every route except `GET /health` needs `Authorization: Bearer <Cognito access token>` (HTTP API JWT authorizer; issuer = user pool; audience = both app client IDs).
- **Identity:** `user_id = token claim "sub"`. Read the claims from `event["requestContext"]["authorizer"]["jwt"]["claims"]`.
- **CORS:** origins = CloudFront URL + `http://localhost:5173`; methods GET, POST, OPTIONS; headers `authorization, content-type, x-earshot-sim-user`.
- **Throttling:** stage default rate 500 req/s, burst 1000.
- **Errors:** `{"error":{"code":"<UPPER_SNAKE>","message":"<human text>"}}` with codes `BAD_REQUEST` 400, `UNAUTHORIZED` 401, `FORBIDDEN` 403, `NOT_FOUND` 404, `INTERNAL` 500.
  - **Errors from API Gateway itself** come before any Lambda runs and have the body `{"message":"<text>"}` instead (HTTP APIs can't change it): **401** no, invalid or expired token · **404** unknown route · **429** throttled · a **5xx** if the function crashes or times out. Clients act on the **status code**, not the body. A 429 on `POST /events` means nothing in the request was accepted: retry it like `THROTTLED` (§6).
- **EpisodeCard** (used in many responses):
```json
{"show_id":"920666","episode_id":"16795090","title":"Ep 12: The Vanishing",
 "show_title":"Serial Stories","image_url":"https://...","audio_url":"https://...",
 "duration_sec":2810,"genre":"true-crime","position_sec":734}
```
`position_sec` appears only where noted.

### 7.2 Simulator impersonation rule
The Cognito group **`simulator`** (`cognito:groups` claim; in HTTP API claims it may arrive as the string `"[simulator]"`, so parse defensively) may act on behalf of virtual users:
- `POST /events`: `user_id` in each event is kept **only if** it starts with `sim-`; otherwise the event is rejected `FORBIDDEN_USER`.
- Read routes: header `X-Earshot-Sim-User: sim-000042` makes the request act as that user.
- **Non-simulator callers:** `user_id` is always the token `sub`. The body value and the header are ignored.

### 7.3 Routes

| Method & path | Owner | Response 200 |
|---|---|---|
| `GET /health` | M2 | `{"status":"ok","stage":"<stage>"}` (no auth) |
| `GET /genres` | M2 | `{"genres":[{"id":"true-crime","name":"True Crime"}, ...]}` |
| `GET /shows?genre=<id>&limit=<1..50, default 20>` | M2 | `{"shows":[{"show_id","title","author","image_url","genre","episode_count"}]}` sorted by title |
| `GET /shows/{showId}` | M2 | `{"show":{...show fields, "description"}, "episodes":[EpisodeCard (no position)...]}` newest first; 404 if unknown |
| `GET /progress/{episodeId}` | M2 | `{"episode_id","position_sec","completed","updated_at"}`; if none: `{"episode_id","position_sec":0,"completed":false,"updated_at":null}` |
| `GET /trending?limit=<1..20, default 10>` | M2 | `{"date":"2026-11-02","items":[{...EpisodeCard, "plays":123}]}` (today UTC, plays desc) |
| `GET /home` | M2 | see 7.4 |
| `POST /events` | M3 | see 7.5 |

### 7.4 `GET /home`
```json
{"user_id":"sim-000042","generated_at":1793548801312,"degraded":false,
 "rows":[
   {"id":"continue","title":"Continue Listening","source":"progress","items":[EpisodeCard + position_sec, ...]},
   {"id":"trending","title":"Trending Now","source":"trending","items":[EpisodeCard + "plays"]},
   {"id":"recs-1","title":"Because you listened to Ep 12: The Vanishing","source":"personalized","items":[...]},
   {"id":"recs-2","title":"Because you listened to ...","source":"personalized","items":[...]}
 ]}
```
Rules:
1. **continue:** up to 10 progress items with `completed=false`, newest `updated_at` first. Omit the row if empty.
2. **trending:** top 10 from today's trending. If fewer than 5, fill from `POPULAR`. Omit only if both are empty.
3. **recs:** if flag `recs_enabled` is true and the `RECS` item exists → up to 2 rows with `source:"personalized"`. Otherwise → one row `{"id":"popular","title":"Popular on Earshot","source":"popular_fallback"}` from `POPULAR`, or from `FEATURED` if `POPULAR` is missing.
4. **Fallback on failure:** the recs lookup uses a DynamoDB client with connect/read timeout 0.3 s and 1 retry. Any exception or timeout (or `recs_fault_injection=true`) → use rule 3's fallback, set `"degraded":true`, and emit the `HomeFallback` metric. **`/home` must never return 5xx because of recs.**
5. The response always contains **at least one row** (`FEATURED` guarantees this).
6. Cards are hydrated with `BatchGetItem` (episode items + show `META` for `show_title`).

### 7.5 `POST /events`
Request: `{"events":[Event, ...]}` with 1–25 events and body ≤ 64 KB.
Response **202**: `{"accepted":24,"rejected":[{"index":3,"reason":"INVALID_FIELD:position_sec"}]}`

Ingest behavior:
1. Validate each event (§6). Reject reasons: `INVALID_JSON`, `INVALID_FIELD:<name>`, `FORBIDDEN_USER`, `THROTTLED`.
2. Apply the identity rule (§7.2). Set `server_ts`, and set `schema_version=1` if missing.
3. Publish **one** SNS message to topic `earshot-<stage>-events` (env `TOPIC_ARN`) containing every event that passed steps 1–2, in the §10 message format. Skip the publish if none passed. On a throttling error, retry up to 3 times (backoff 50/100/200 ms). If it still fails, reject every event in the request as `THROTTLED`.
4. Whole body invalid / not JSON / >25 events → **400**.
5. Emit metrics `EventsAccepted`, `EventsRejected`.

The topic and queues are in the base stack, so ingest works even while the pipeline is down: events wait in the queues until it's back up.

**Definition of "lost event" (for S4):** accepted by the API (counted in `accepted`) but never stored in S3. Rejected events are reported back to the sender, so they aren't counted as lost.

---

## 8. Contract: DynamoDB single table

Table **`earshot-<stage>-main`** · on-demand · `PK` (S) + `SK` (S) · GSI **`GSI1`** on `GSI1PK` (S) + `GSI1SK` (S), projection ALL · TTL attribute **`ttl`** (epoch seconds).

### 8.1 Items

| Item | PK | SK | Attributes | Writer | Readers |
|---|---|---|---|---|---|
| Show | `SHOW#<show_id>` | `META` | `show_id, title, author, description, image_url, genre, episode_count`, `GSI1PK=GENRE#<genre>`, `GSI1SK=SHOW#<lowercase title>` | M2 seed | M2 |
| Episode | `SHOW#<show_id>` | `EP#<episode_id>` | `show_id, episode_id, title, audio_url, duration_sec, published_at (epoch s), image_url, genre` | M2 seed | M2, M3 sim |
| Featured | `FEATURED` | `GLOBAL` | `items: [{show_id, episode_id}]` (20 hand-picked, verified playable) | M2 seed | M2 |
| Progress | `USER#<user_id>` | `PROG#<episode_id>` | `show_id, episode_id, position_sec, duration_sec, completed (BOOL), client_ts (N ms), updated_at (N ms)` | **M4** | M2 |
| Recs | `USER#<user_id>` | `RECS` | `rows: [{seed_show_id, seed_episode_id, items:[{show_id, episode_id, score}]}]` (≤ 2 rows × 10 items), `generated_at, run_id` | **M5** | M2 |
| Popular | `POPULAR` | `GLOBAL` | `items: [{show_id, episode_id, plays}]` (top 20, last 7 days), `generated_at, run_id` | **M5** | M2 |
| Trending counter | `TREND#<yyyy-mm-dd>` | `EP#<episode_id>` | `plays (N), show_id`, `ttl = +8 days` | **M4** | M2 |
| Dedupe marker | `EVT#<event_id>` | `EVT` | `ttl = +24 h` | **M4** | M4 |
| QoE window | `QOE#<region>` | `MIN#<yyyymmddHHMM>` | `buffers (N)`, `ttl = +1 day` | **M4** | M4 |

### 8.2 Required write patterns (M4)
- **Progress (every event type):** `UpdateItem` SET fields, with `ConditionExpression: attribute_not_exists(client_ts) OR client_ts < :ts`. `ConditionalCheckFailedException` = stale event → ignore, count `StaleEvents`.
- **Trending (`play` only):** `TransactWriteItems` = [Put dedupe marker with `attribute_not_exists(PK)`, Update trending counter `ADD plays :1`]. Cancelled because of the marker condition = duplicate → skip, count `DuplicateEvents`. This makes trending **exact** even with retries.
- **QoE (`buffer` only):** Put dedupe marker (conditional). If that succeeds, `UpdateItem ADD buffers :1` with `ReturnValues=UPDATED_NEW`. If the new value **equals** `QOE_THRESHOLD` (env, default `100` per region per minute), publish **one** SNS message to the QoE topic. (A crash between the two writes may undercount by 1; acceptable for alerting.)
- Trending date and QoE minute come from **`server_ts`** (UTC).

### 8.3 Genres (fixed)
`true-crime` True Crime · `comedy` Comedy · `news` News · `technology` Technology · `business` Business · `science` Science · `sports` Sports · `history` History

Catalog target: **~50 shows (≈6 per genre) × ~20 newest episodes ≈ 1,000 episodes**.

---

## 9. Contract: names, SSM parameters, flags

`config.py` builds every name from `stage`. Use these exact patterns:

| Resource | Name |
|---|---|
| DynamoDB table | `earshot-<stage>-main` |
| Lake bucket | `earshot-<stage>-lake-<account_id>` |
| Web bucket | `earshot-<stage>-web-<account_id>` |
| SNS events topic | `earshot-<stage>-events` |
| SQS queues | `earshot-<stage>-hot` (processor), `earshot-<stage>-cold` (archiver) |
| Glue database | `earshot_<stage>` (hyphens → underscores) |
| Glue table | `events` |
| Athena workgroup | `earshot-<stage>` (results `s3://<lake>/athena-results/`, 1 GB per-query scan cutoff) |
| SNS alert topics | `earshot-<stage>-qoe-alerts`, `earshot-<stage>-ops-alerts` |
| SQS DLQs | `earshot-<stage>-processor-dlq`, `earshot-<stage>-archiver-dlq` |
| State machine | `earshot-<stage>-recs` |
| Cognito domain prefix | `earshot-<stage>-<last 6 digits of account_id>` |
| Lambda functions | `earshot-<stage>-api`, `-ingest`, `-processor`, `-archiver`, `-recs-writer` |

**S3 lake layout:**
```
events/dt=YYYY-MM-DD/hour=HH/*.json.gz      ← archiver (dt/hour from each event's server_ts, UTC)
recs-runs/<run_id>/                         ← Athena outputs used by recs writer
athena-results/                             ← workgroup results (lifecycle: expire 7 days)
```
Glue table `events`: **gzipped JSON Lines**, one §6 event per line with exactly the §6 fields. SerDe `org.openx.data.jsonserde.JsonSerDe`, input format `org.apache.hadoop.mapred.TextInputFormat`, output format `org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat`, `classification=json`. Columns exactly as in §6 (`int` for int fields, `bigint` for `client_ts`/`server_ts`), partition keys `dt` (string) and `hour` (string), **partition projection** enabled (`dt` date `yyyy-MM-dd` range `2026-09-01,NOW`; `hour` integer 0–23 with 2 digits). No crawlers, no `MSCK REPAIR`.

Why JSON and not Parquet: Firehose did the Parquet conversion, and writing Parquet in a Lambda needs a library our stdlib + boto3 rule doesn't allow (§0). Athena queries both the same way.

Partitions come from `server_ts`, not arrival time, so events that waited in the cold queue (pipeline down) still land in the right hour.

**SSM parameters (String, Standard tier):**

| Parameter | Value | Written by |
|---|---|---|
| `/earshot/<stage>/api/url` | API base URL | Base stack |
| `/earshot/<stage>/cognito/user-pool-id` | id | Base stack |
| `/earshot/<stage>/cognito/web-client-id` | id | Base stack |
| `/earshot/<stage>/cognito/sim-client-id` | id (USER_PASSWORD_AUTH enabled) | Base stack |
| `/earshot/<stage>/flags` | JSON `{"recs_enabled":true,"recs_fault_injection":false}` | Base stack (initial); `scripts/set_flag.py` |
| `/earshot/<stage>/sim/password` | SecureString (AWS-managed key), simulator user password | Manually, once |
| `/earshot/<stage>/podcastindex/key`, `.../secret` | SecureString, Podcast Index credentials | Manually (M2 only) |

API Lambdas cache `flags` for **10 s**.

**Lambda environment variables:** `STAGE`, `TABLE_NAME`, `TOPIC_ARN` (ingest: the SNS events topic), `QOE_TOPIC_ARN`, `QOE_THRESHOLD`, `FLAGS_PARAM`, `LAKE_BUCKET`, `ALLOWED_GENRES` (comma list). Each function gets only what it uses.

**Cognito:** user pool with email sign-in, self sign-up on, Essentials/Lite tier (free ≤ 10k MAU). Groups: `listeners` (default) and `simulator`. Two app clients without secrets: **web** (auth code + PKCE, managed login, callbacks = CloudFront URL + `http://localhost:5173`) and **sim** (`USER_PASSWORD_AUTH`). One user `sim-bot@earshot.test` in `simulator`. The API uses **access tokens**.

**Web runtime config:** the base stack writes `config.json` to the web bucket:
`{"apiUrl","region","userPoolId","webClientId","cognitoDomain","stage"}`. The app fetches it at startup (no rebuild per stage). `VITE_USE_MOCKS=true` serves `contracts/samples/*.json` instead.

---

## 10. Processing, batch and monitoring specs

**Event queues (base stack).** This replaced Kinesis and Firehose, which Free plan accounts can't use (§3).
- **Topic:** SNS standard topic `earshot-<stage>-events` (M3), no encryption.
- **Queues:** two SQS standard queues subscribe to it with **raw message delivery**: `-hot` (M4, read by the processor) and `-cold` (M5, read by the archiver). Each consumer owns its queue and subscription.
- **Queue settings (both):**
  - SQS-managed encryption (SNS can't deliver to queues using the AWS-managed KMS key).
  - 14-day retention, so events wait while the pipeline is down.
  - Redrive to the DLQ after 5 receives (DLQs: same encryption, 14-day retention).
  - Visibility timeout: 300 s (hot), 900 s (cold). That's at least 6× the function timeout plus the batching window.

**Message format.** One SNS message per accepted `POST /events` request (§7.5). The body is JSON `{"events": [Event, ...]}` with the 1–25 accepted events, already enriched (`user_id`, `server_ts`, `schema_version`; §6). With raw delivery, each SQS message body is exactly this. SQS standard queues deliver **at least once and in no particular order**: the processor's writes (§8.2) and the lake queries (`DISTINCT event_id`) already handle both.

**SQS triggers (event source mappings, pipeline stack):**

| Function | Queue | Batch size | Batching window | Max concurrency | Report batch item failures |
|---|---|---|---|---|---|
| processor (M4) | hot | 10 | 0 s | 5 | on |
| archiver (M5) | cold | 1000 | 60 s | 2 | on |

They live in the pipeline stack because Lambda polls a queue even when it's empty: about 650k SQS requests a month per queue, which is most of the 1M-request free tier.

**Processor (M4):** returns `batchItemFailures` (by `messageId`) only for transient AWS errors. A malformed message or event is logged and skipped (it isn't retried forever). Processing is idempotent (§8.2), so a retried message is safe.

**Archiver (M5, replaces Firehose):** `earshot-<stage>-archiver`, handler `archiver.handler.main`, env `LAKE_BUCKET`, timeout 60 s.
- For each batch, group the events by the UTC hour of `server_ts`.
- Write one gzipped JSON Lines object per group to `s3://<lake>/events/dt=YYYY-MM-DD/hour=HH/<uuid>.json.gz`: one §6 event per line, nothing else.
- If a write fails, report every message in the batch as failed. The retry may write some events twice, which is fine because every query counts `DISTINCT event_id`.

**Recommendations (M5), Step Functions `earshot-<stage>-recs`:**
1. Parallel: Athena `recs.sql` and `popular.sql` (`startQueryExecution.sync`, workgroup `earshot-<stage>`, output under `recs-runs/<run_id>/`).
2. Recs writer Lambda reads both result CSVs from S3 and writes `RECS` items (BatchWriteItem) + the `POPULAR` item.
3. Output `{run_id, users_written, popular_count}`.

Algorithm (`recs.sql`, last 30 days of `play` events):
- `(user_id, episode_id)` distinct pairs.
- Co-occurrence: count of users who played both A and B.
- For each user, take their **2 most recent distinct played episodes** as seeds. For each seed, take the top 10 co-played episodes the user hasn't played, by co-count.
- If fewer than 10, pad with the most-played episodes in the seed's genre that the user hasn't played.
- Only users with **≥ 3 distinct plays** get `RECS`.

`popular.sql`: top 20 episodes by distinct `play` events, last 7 days.

**Custom metrics (namespace `Earshot`, dimension `Stage`; emit with CloudWatch Embedded Metric Format in logs, about 8 metrics total):**
`EventsAccepted`, `EventsRejected` (M3) · `PlaysCounted`, `DuplicateEvents`, `StaleEvents`, `QoEAlertsSent` (M4) · `HomeFallback` (M2) · `RecsUsersWritten` (M5)

**Dashboard `earshot-<stage>` (M6):** API count/5xx/p95 latency; Lambda errors/throttles/duration (5 functions); for both queues `NumberOfMessagesSent`, `ApproximateNumberOfMessagesVisible` and `ApproximateAgeOfOldestMessage`; DynamoDB consumed WCU/RCU + throttles; all 8 custom metrics.

**Alarms (≤ 10, to `ops-alerts`):** hot queue oldest message > 60 s (created in the pipeline stack, so it only exists while the processor is supposed to be running); either DLQ visible messages > 0; API 5xx rate > 1 % (5 min); any Lambda throttles > 0; archiver errors > 0.

---

## 11. Simulator spec (M3)

CLI (runs on the EC2 instance through SSM Session Manager, or locally):
```
python -m simulator run      --stage prod --users 2000 --rate 500 --duration 600 --seed 42 [--mode normal|buffer-storm --storm-region us-west]
python -m simulator generate --out events.jsonl --users 200 --events 10000 --shuffle --dup-rate 0.10 --seed 7
python -m simulator replay   --file events.jsonl --direct --stage <stage>   # publishes straight to the SNS events topic (§10 format); sets server_ts itself
```
- Virtual users `sim-000000 … sim-NNNNNN`, each with 2 favorite genres. Episode choice is affinity-weighted plus Zipf popularity. Users continue unfinished episodes 60 % of the time.
- Uses the **committed catalog snapshot** (`contracts/samples/catalog.json`), so IDs match every account.
- Authenticates as `sim-bot` through the `sim` app client. Refreshes the token before expiry.
- Sends batches of 25 to `POST /events`. Retries only `THROTTLED`.
- At the end, writes a run report: `{"run_id","start_ms","end_ms","sent","accepted","rejected_by_reason":{...}}`.
- `buffer-storm` mode: ≥ 100 `buffer` events/min in one region (QoE threshold is 100).
- Files from `generate` are the fixtures M4 and M5 use to build and test **without AWS**.

---

## 12. Working agreements

- **Updating this file:**
  - **Non-contract sections** (§1–§5, §10–§14): any member may update through a normal PR with one review.
  - **Contract sections** (§6–§9) and `contracts/`: PR labelled `contract-change`, approved by **every affected owner + M6**. While status is `DRAFT`, anything can change. Once it's `FROZEN`, only **additive** changes (new optional field, new route, new item type). Never rename or remove a field.
  - Every change gets a §15 Changelog line.
- **Updating `TRACKER.md`:** each member keeps their own rows current. Agents update rows as part of their PR (rule 10). Anyone may add tasks; only the owner (or M6) marks a task `done`. Blockers go to the group chat, not a table.
- **Branches:** `m<#>/<short-desc>` (e.g. `m4/progress-conditional-write`). PR to `main`, one teammate review, squash merge. **CI must show ✅ before merging** (`.github/workflows/ci.yml` runs `make lint`, `make test`, `make synth`), so `main` always synthesizes cleanly.
- **Public repo:** never commit AWS account IDs, emails, keys or passwords.
- **Commits:** `<area>: <imperative summary>` (e.g. `processor: dedupe play events with transactions`).
- **Definition of done** for any task: code + unit tests for core logic + deployed and verified in your own stage + `TRACKER.md` row updated + any contract fixture updated.
- **Mocks first:** build against `contracts/samples/` before the real upstream exists.
- **Cite AI use:** keep a line in `docs/ai-usage.md` (tool, what for) for the final slides.

---

## 13. Role briefs (task list for each role: `TRACKER.md`)

**M1 (Frontend & Auth):** React/Vite/TS app with pages Home (rows from `/home`), Genre browse, Show detail, persistent Player bar (HTML5 `<audio>`), Live Trending (polls `/trending` every 5 s), and a Settings region selector (for demos). Cognito managed login via `react-oidc-context`. Resume: on play, `GET /progress/{id}` then set `currentTime`. Event emitter per §6 rules. Mock mode with `contracts/samples`. Construct: Cognito (pool, groups, 2 clients, domain, sim-bot user via script), web bucket, CloudFront with OAC, `config.json`.

**M2 (API & Catalog):** One API Lambda with a small router for all GET routes (§7.3, §7.4), including the fallback logic, flags cache and hydration. Catalog scripts: `fetch_catalog.py` (Podcast Index API → `catalog.json`, run once, committed), `seed_catalog.py` (snapshot → DynamoDB incl. `FEATURED`). Construct: HTTP API, JWT authorizer, routes, CORS, throttling, API Lambda. The API construct takes M3's ingest function as a prop and wires it to `POST /events`.

**M3 (Ingest & Simulator):** Ingest Lambda (§7.5) with the validation shared in `services/shared/validate.py`. `constructs/topic.py` (base) creates the SNS events topic. `constructs/ingest.py` (base) creates the function and grants it publish on the topic. Simulator (§11), committed `contracts/samples/events.jsonl`. EC2 construct: t3.micro AL2023, default VPC public subnet, no inbound SG rules, instance role with SSM core + read of the simulator S3 asset + read of `/earshot/<stage>/*` params + publish on the events topic (for `replay --direct`); user-data installs Python deps and unpacks the simulator.

**M4 (Real-time processing):** Processor Lambda (§8.2, §10) reading SQS messages from the hot queue, with partial batch failures. `constructs/processing.py`: the hot queue, its DLQ and its subscription to the events topic in base, and the SQS trigger in the pipeline stack. Owns the **S3 correctness replay test** and the **S9 QoE test** logic.

**M5 (Lake & Recs):** Glue database and `events` table (JSON, partition projection; base), the archiver (replaces Firehose: `services/archiver/` and `constructs/archiver.py`, with the cold queue, its DLQ and subscription in base and its SQS trigger in pipeline), Athena workgroup, SQL in `athena/`, Step Functions + recs writer (base). Owns the **S5 reconciliation** and **S7 recs coverage** tests.

**M6 (Platform & Testing):** CDK app/stacks/config/stubs, Makefile + scripts, monitoring construct, Locust (`tests/load/`), acceptance harness for S1–S10 (`tests/acceptance/`), `docs/results.md`, the cost tracker, the shared `prod` account and team IAM users, and integration gates.

---

## 14. Success criteria (what "working" means)

| # | Criterion | Target |
|---|---|---|
| S1 | End-to-end | New user: sign up → log in → browse → play → pause → resume |
| S2 | Resume freshness/accuracy | Visible in API < 5 s after pause (p95 of 20 trials); resume within ±2 s |
| S3 | Bad-input correctness | 10k shuffled events with 10 % duplicates → 0 wrong positions, 0 double counts |
| S4 | Throughput, no loss | 500 events/s for 10 min; accepted = processed = stored (Athena distinct count) |
| S5 | Hot vs cold agreement | DynamoDB trending vs Athena distinct plays within 1 % |
| S6 | API performance | `/home` p95 < 500 ms at 50 concurrent users, < 1 % errors (Locust from EC2) |
| S7 | Personalization | 100 % of sampled users with ≥ 3 plays get a personalized row; new users get the fallback; never empty |
| S8 | Graceful degradation | `recs_enabled=false` **and** `recs_fault_injection=true` → `/home` 0 × 5xx, `degraded:true` |
| S9 | Alerting | Buffer storm in one region → SNS email < 2 min |
| S10 | Cost & automation | Semester < $30 (shared account); `pipeline-up` < 10 min; full deploy from scratch < 25 min; after `pipeline-down`, 0 hourly-billed resources |

---

## 15. Changelog

Add the newest entry at the top: `YYYY-MM-DD · M<#> · §<section> · what changed and why`.

| Date | Who | Section | Change |
|---|---|---|---|
| 2026-11-29 | All | §6–§9 | G0-1: contracts §6–§9 reviewed and approved on GitHub by all 6 members; status `DRAFT` → `FROZEN`. From now on only additive changes (new optional field, new route, new item type) through a `contract-change` PR (§12); never rename or remove a field. Includes M4-08's QoE threshold of 100 (§8.2) |
| 2026-11-29 | M4 | §8.2, §11 | Raise `QOE_THRESHOLD` from 30 to 100 for the 100 events/s demo load. Seed-42, 2,000-user, 10-minute normal simulations averaged 221.0/137.4/118.6/82.6 buffers/min (us-east/us-west/eu-west/ap-south) at 500 events/s and 43.4/28.8/23.8/17.6 at 100 events/s. At 500 events/s, alerts are expected. Update S9 to send 200 buffers in one region inside one minute window, because 120 could split across two minute windows |
| 2026-11-29 | M4 | §10 | Lower the hot processor mapping batch size from 100 to 10 and remove its batching window (0 s). In `josh`, the old mapping produced two S2 timeouts at 10 s; DynamoDB writes lagged `client_ts` by 21.0–25.9 s while queue age stayed 0 and processor execution took 0.13–1.06 s. The new mapping passed two 20-trial S2 runs (p95 619.2 ms and 407.4 ms; no position mismatches) |
| 2026-11-26 | M5 | §10 | M5-05 recs job. Runs on demand (no schedule): Step Functions console, or `aws stepfunctions start-execution --state-machine-arn <arn>`. `run_id` is the execution's name; the windows end at the start time, or at the optional input `{"as_of": "<ISO time>"}`. Both queries write to `recs-runs/<run_id>/`. The Athena steps are hand-written states, not CDK's `AthenaStartQueryExecution`, which grants every S3 object, bucket creation and Glue writes; the role gets only this stage's workgroup, events table, `events/` reads, `recs-runs/` writes and the writer. No CloudWatch log group: Standard executions keep 90 days of history in the console. Writer timeout 120 s |
| 2026-11-26 | M5 | §8.1, §10 | M5-04 recs writer. Input from the state machine: `{"run_id", "recs_csv", "popular_csv"}`, the `s3://` paths of the two Athena results; anything outside `s3://<lake>/recs-runs/` is refused. Both results are parsed completely before any write, so a malformed result fails the run and the previous items stay. Each user's `RECS` item is replaced whole; a user who no longer qualifies keeps their last item (no cleanup scan or expiry). An empty `popular.sql` result still writes `POPULAR` with `items: []` (`/home` treats it like a missing item) |
| 2026-11-26 | M1 | §9 | Login page: separate **Log in** and **Sign up** buttons. Sign up runs the same code + PKCE flow on Cognito's `/signup` page (it takes the same parameters as `/oauth2/authorize` and returns the same code), so nothing changes for the API or the web client |
| 2026-11-26 | M1 | §6 | M1-08: the web player also retries a batch after a network error, 429 or 5xx (≤ 3 times, backoff 0.5/1/2 s + jitter), not only `THROTTLED` rejects: each event has its own `event_id` and the backend never double-counts one, so a resend is safe. Other rejects and 400/401/403 are dropped and logged. The resume jump (M1-07) is reported as a normal `seek`. A new `session_id` starts each time an episode is loaded; switching episodes or closing the player first reports a `pause` for the old one |
| 2026-11-26 | M1 | §6 | M1-07: the web player starts playback right away, then asks `GET /progress/{id}` and seeks to the saved position (S2's ±2 s). A position within 15 s of the end, or `completed`, starts over. If the API doesn't answer within 2.5 s, playback continues from the card's `position_sec` (or 0) |
| 2026-11-26 | M1 | §6 | M1-06: the web app's listening region (§6 `region`) defaults to `us-east` and is picked on Settings; it's stored in `localStorage` (`earshot.region`), so it applies to every event the browser sends. Live Trending polls `GET /trending?limit=20` every 5 s and pauses while the tab is hidden |
| 2026-11-25 | M5 | §10 | M5-02 archiver. A message whose body isn't `{"events": [...]}` is reported as failed on its own (unlike the processor, which skips it), so after 5 receives it lands in the DLQ and is alarmed instead of silently missing from the lake. An event without every §6 field or a usable `server_ts` is skipped and logged. No `ContentEncoding` header on the `.json.gz` objects. No custom metric. A failed S3 write is *reported* (whole batch), not raised, so the "archiver errors" alarm doesn't see it: it shows as an ERROR log line and, after 5 tries, in the DLQ alarm |
| 2026-11-25 | M1 | §9 | M1-05: the web app's redirect URI is the page's own origin with no trailing slash (the CloudFront URL or `http://localhost:5173`, matching the web client's callbacks). Tokens live in `localStorage` and renew silently; a 401 from the API signs the user out of the app. Log out also calls Cognito's `/logout` with `logout_uri` = the same origin |
| 2026-11-25 | M1 | §9 | M1-04: `config.json`'s `cognitoDomain` is the managed login **base URL** (`https://<prefix>.auth.us-east-1.amazoncognito.com`), not only the prefix. Values that don't exist yet are empty strings. The web build's own `config.json` (local dev values from `web/public`) is never uploaded. Every deploy invalidates `/*`, so a new build and config show up right away |
| 2026-11-25 | M2 | §7.1 | Errors made by API Gateway itself (401 bad or missing token, 404 unknown route, 429 throttled, 5xx when the function fails) have the body `{"message":...}`, not `{"error":{...}}`: HTTP APIs can't customize them (found in the M2 recheck). Clients go by the status code; a 429 on `POST /events` is retried like `THROTTLED` |
| 2026-11-25 | M6 | §6–§9 | G0-1 freeze undone: #46 set the status to `FROZEN` before anyone had approved it, so it's back to `DRAFT`. The freeze is redone in a new PR that can only merge once all 6 members have approved |
| 2026-11-25 | M6 | §5, §10 | M6-05: **alarms are created in `prod` only.** The 6 §10 alarms use 7 of the account's 10 free alarm metrics (the 5xx rate uses 2), so any extra stage in the shared account would go over. Every stage still gets the dashboard (3 are free per account). Other stages' alarms can't be tested, so check alarm behaviour in `prod`. The hot queue age alarm is in the pipeline stack and references the ops topic by ARN. If members need alarms in their own stages later, switch to every stage plus a rule to tear extra shared-account stages down quickly |
| 2026-11-25 | M6 | §5, §14 | M6-08: `make cost-check` lists anything hourly-billed in the account (EC2, Elastic IPs, NAT gateways, load balancers) plus leftover session stacks; `make pipeline-down` now runs it at the end. Kinesis and Firehose aren't checked, since the Free plan blocks them. S10's automated part uses the same checks |
| 2026-11-25 | M6 | §14 | M6-07 acceptance harness: one module per criterion, `tests/acceptance/s<N>_<name>.py`, with `CRITERION`, `TITLE`, `OWNER`, `TARGET` and `run(ctx) -> Measurement`. Each owner fills in their own module (M4-06 writes `s3_replay.py`, for example). `make acceptance STAGE=<s> [ONLY=S1,S10]`; only `prod` runs update `docs/results.md`, and NOT IMPLEMENTED never overwrites a row, so results recorded by hand stay. Checks sign in as `sim-bot` through the sim client |
| 2026-11-25 | M1 | §9 | M1-03: `scripts/create_sim_bot.py` creates the `sim-bot` user and can also create the one-time `/earshot/<stage>/sim/password` SecureString (`--generate-password`, a random 32-character password; never overwrites an existing one), so nobody has to make up and type a password. The user's password is set as permanent, so the simulator's first `USER_PASSWORD_AUTH` login works |
| 2026-11-24 | M1 | §3 | M1-01: the web app is styled with **Tailwind CSS v4** and uses **lucide-react** icons (both frontend-only; nothing changes for Lambdas or infra). Mock mode builds `/shows` and `/shows/{id}` responses from `catalog.json` with the §7.3 shape, and the mock fixtures are left out of normal builds |
| 2026-11-24 | M2 | §7.4 | M2-06 `/home`: rows hold at most 10 items. Trending with fewer than 5 items is filled up to 10 from `POPULAR` (no repeats; those items carry POPULAR's 7-day `plays`). Fault injection degrades even when `recs_enabled` is false (S8 sets both); `recs_enabled=false` alone gives the fallback **without** `degraded`. The recs lookup and its hydration are both inside the fallback guard. If SSM can't be read, the last known flags (or the defaults) are used. The fallback row has plain EpisodeCards. A RECS row whose seed left the catalog is titled "Recommended for you" |
| 2026-11-24 | M2 | §7.3 | M2-05: `GET /shows` needs `genre` (400 `BAD_REQUEST` without it or for an unknown genre). `GET /progress` reads with `ConsistentRead` so a pause shows up at once (S2). `/trending` skips counters whose episode isn't in the catalog and fills up from the next ranks. Identity (§7.2): a simulator caller whose `X-Earshot-Sim-User` isn't `sim-*` gets 403 `FORBIDDEN` |
| 2026-11-24 | M2 | §7.1 | M2-04: routes need a token by default but **no OAuth scopes** (web and sim access tokens carry different scopes). `/earshot/<stage>/api/url` has no trailing slash, so clients append paths like `/home`. Without a user pool the HTTP API isn't created (never an open API) |
| 2026-11-24 | M1 | §9 | M1-02: the user pool uses the **Essentials** plan (not Lite): managed login needs Essentials, Lite only has the classic hosted UI. Both are free up to 10k MAU. The web client allows only `ALLOW_REFRESH_TOKEN_AUTH` as a direct flow (sign-in is on the managed login pages); the sim client allows `USER_PASSWORD_AUTH` + refresh. The web client gets the default managed login style (the login page needs one). Nobody is added to `listeners` automatically: only `simulator` membership matters to the API (§7.2) |
| 2026-11-20 | M5 | §9, §10 | M5-08: the `events` table reads gzipped JSON Lines as §9 specifies, with **no SerDe options**: `ignore.malformed.json` stays off, so a malformed line fails the query instead of being dropped. The queries in `athena/` keep their 4 parameters unchanged; with `dt` now the date of `server_ts`, the extra day in `dt_to` is only a margin |
| 2026-11-16 | M3 | §11 | M3-08: `run --mode buffer-storm` adds `--storm-rate` (default 3/s = 180/min) distinct buffer events in the storm region on top of normal traffic |
| 2026-11-16 | M3 | §11 | M3-06: run reports go to `runs/<run_id>.run-report.json` (git-ignored) |
| 2026-11-16 | M3 | §11 | M3-05: `simulator generate --events N` counts lines including duplicates (`round(N × dup-rate)` copies with a later `server_ts`, as a client retry would get); generated events are already enriched. `replay --direct` sets `server_ts` to the publish time unless `--keep-server-ts` |
| 2026-11-16 | M3 | §7.5 | M3-02: ingest also retries transient SNS errors (not only throttling), and turns any final publish failure into `THROTTLED`, so the client retries instead of losing events |
| 2026-11-16 | M3 | §6, §7.5 | M3-01: `shared.validate.validate_event(raw, now_ms=, allowed_genres=)` checks the client fields only (not `user_id`/`server_ts`, which ingest sets), accepts integral floats for int fields (browser JSON), and limits ids to 64 chars. Unknown fields are dropped |
| 2026-11-08 | M6 | §5 | Prod rule 4 exception: a member whose own AWS account can't run Earshot (M2's only allows us-east-2) may deploy their own stage in the shared account. They post in the group chat and remove it with `make destroy-all STAGE=<name>` when done. AGENTS.md, README and TRACKER updated to match |
| 2026-11-08 | M6 | §0–§5, §7.1, §7.5, §9–§11, §13 | **Contract change: Kinesis + Firehose → SNS topic feeding two SQS queues** (both are blocked on the Free plan). Ingest publishes one SNS message per accepted request (`{"events":[...]}`) to `earshot-<stage>-events`. Raw-delivery subscriptions feed `-hot` (processor, M4) and `-cold` (new archiver Lambda, M5, replaces Firehose). Topic, queues and DLQs are in base; the two SQS triggers are in pipeline (idle polling). The lake is gzipped JSON Lines partitioned by `server_ts` (Parquet needed Firehose). `PIPELINE_OFFLINE` is removed, because ingest no longer depends on the pipeline. Names: `events_topic`, `hot_queue`, `cold_queue`, `archiver_dlq`, function `archiver`; removed `stream_name`/`firehose_name`. Stubs: `stream.py` → `topic.py`, `firehose.py` → `archiver.py` |
| 2026-11-08 | M6 | §3, §5 | M6-03 finding: **Free plan accounts can't use Kinesis Data Streams or Amazon Data Firehose** (`SubscriptionRequiredException` on every call; service check Nov 7, read-only CLI check Nov 8). Everything else in §3 works. The service check now tests SNS → SQS → Lambda instead. The design change that replaces Kinesis and Firehose (SNS topic feeding two SQS queues) comes in a separate `contract-change` PR |
| 2026-11-07 | M2 | §8.1 | M2-02: `catalog.json` gains `featured: [{show_id, episode_id}]`, the 20 hand-picked episodes the seed script writes to the `FEATURED` item. `scripts/catalog/check_featured.py` checks they still play (final URL https, serves audio); run it the day before the demo |
| 2026-11-07 | M2 | §8.1 | M2-01: `catalog.json` is `{source, generated_at, shows[], episodes[]}`. Entries have exactly the §8.1 Show/Episode attributes (no table keys). Only episodes with an https audio URL and a duration of 1 s–24 h; `episode_count` = the show's episodes in the snapshot; each show has one genre. `fetch_catalog.check_catalog()` checks all of this, and a unit test runs it on the committed file |
| 2026-11-07 | M6 | §5 | M6-03: `make service-check` deploys a throwaway `earshot-<stage>-servicecheck` stack (one tiny resource per approved service), prints the account limits, then destroys it; `make account-check` shows the limits alone. `names.STACKS` includes `servicecheck`; `StageConfig.prefix` added |
| 2026-11-07 | M5 | §10 | M5-03 Athena SQL. Every query in `athena/` takes 4 positional parameters, `dt_from, dt_to, start_ms, end_ms` (`dt_to` = the day after the window, for late arrivals), and never reads the clock. `recs.sql`: seeds are the 2 most recent plays by `server_ts`; "hasn't played" means within the 30-day window; filler has `score` 0; a user's two rows may share an episode. Output, one row per item: `user_id, seed_rank, seed_show_id, seed_episode_id, item_rank, show_id, episode_id, score, source` |
| 2026-11-07 | M6 | §5 | M6-02: shared `prod` account set up. **Every member can now deploy prod** (group `earshot-team`: PowerUserAccess + own access keys), through the `earshot-prod` CLI profile and the 5 prod rules. Replaces "only M6 touches prod". Bootstrap stays with M6 |
| 2026-11-04 | M5 | §9, §10 | M5-01: the Athena workgroup does **not** enforce its configuration. Enforcing would override each query's output location, and the recs job writes under `recs-runs/<run_id>/` (§10). The 1 GB per-query cutoff applies to every query either way |
| 2026-10-19 | M6 | §0, §3, §12 | Added CI (M6-04): lint, tests and synth on every PR; merge only on ✅. Removed the TRACKER Blockers table (blockers go to the group chat). Node 22+ (20 is EOL). No account IDs/emails in the public repo |
| 2026-10-19 | M6 | §4, §5 | M6-01 skeleton. **Pipeline now references base by name/ARN, not CDK props** (avoids CloudFormation export locks). `core.py` owns the table, lake bucket, SNS topics and flags param. `services/shared/names.py` is the single source of names. Lambdas use `common.python_function`. Dropped `contracts/event.schema.json` and `api.md` copies (§6/§7 are the contract; copies would drift) |
| 2026-09-27 | Team | All | v1 created: architecture, contracts §6–§9 (DRAFT), CDK Python, stdlib-only Lambdas, committed catalog snapshot, SQS DLQ, simulator group |
