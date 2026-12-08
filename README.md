<div align="center">

# 🎧 Earshot

### *Every story, within earshot.*

**A podcast streaming web app with a real-time analytics pipeline, built on AWS serverless services.**

[![Live App](https://img.shields.io/badge/Live_App-Open_Earshot-7c3aed?style=for-the-badge&logo=amazoncloudwatch&logoColor=white)](https://d3vq0hlmickrxd.cloudfront.net)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org)
[![AWS](https://img.shields.io/badge/AWS-Serverless-FF9900?style=for-the-badge&logo=amazonwebservices&logoColor=white)](https://aws.amazon.com)
[![AWS CDK](https://img.shields.io/badge/AWS_CDK-v2-232F3E?style=for-the-badge&logo=amazonwebservices&logoColor=white)](https://aws.amazon.com/cdk/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org)

**[🚀 Try it live](https://d3vq0hlmickrxd.cloudfront.net)** · **[📊 Results](docs/results.md)** · **[📐 Architecture](CONTEXT.md)** · **[📋 Requirements](docs/BRD.md)**

</div>

---

## ✨ About

Earshot is a podcast app you open in your browser. You sign up, browse 48 real podcasts across 8 genres, and press play. Earshot remembers where you stopped, shows what is trending **right now**, and recommends shows based on what you listen to.

Behind the player sits a cloud data pipeline. Every play, pause, seek and 15 second heartbeat becomes an event. Those events flow through AWS in two ways:

- 🔥 **Hot path:** updates your saved position and the live trending chart within seconds.
- 🧊 **Cold path:** stores every event in an S3 data lake that we can query with SQL, and that feeds the recommendations job.

Audio streams straight from each publisher's public feed. Earshot stores only show details and listening events, never audio files.

Earshot was built by a team of six for **MSML 650 Cloud Computing (Fall 2026)** at the University of Maryland.

## 🚀 Try It Live

👉 **[Open Earshot](https://d3vq0hlmickrxd.cloudfront.net)**

1. Click **Sign up**, enter your email and confirm the code we send you.
2. Pick any show on **Home** and press play.
3. Pause, then reload the page. Your episode picks up where you left off ("Resumed at m:ss").
4. Open **Live Trending** to watch the chart refresh every 5 seconds.

> The live data pipeline runs only while we demo it, to keep costs near zero. When it is off, the app still works and Home falls back to a "Popular on Earshot" row.

## 📸 Screenshots

<div align="center">

| Login | Home |
|:---:|:---:|
| <img src="SCREENSHOT_LOGIN" width="420" alt="Earshot login page with a moving cover collage"> | <img src="SCREENSHOT_HOME" width="420" alt="Earshot home page with hero spotlight and podcast rows"> |
| **Live Trending** | **Player and resume** |
| <img src="SCREENSHOT_TRENDING" width="420" alt="Live trending chart"> | <img src="SCREENSHOT_PLAYER" width="420" alt="Player dock showing Resumed at"> |

</div>

## 🎯 Features

| | Feature | What it does |
|---|---|---|
| 🔐 | **Sign up and log in** | Amazon Cognito managed login with secure code + PKCE. Separate Log in and Sign up buttons |
| 🏠 | **Home** | Hero spotlight, genre chips, Continue Listening, ranked Top Podcasts Today, and "Because you listened to…" rows |
| 🗂️ | **Browse** | Every show in a genre, with shareable links like `/browse?genre=history` |
| 📈 | **Live Trending** | Top shows right now, refreshed every 5 seconds, with rank movement |
| ▶️ | **Player** | Persistent player bar that follows you between pages |
| ⏯️ | **Resume anywhere** | Your position is saved, so you can continue on another device |
| 🔎 | **Search** | Find a show by name from anywhere in the app |
| ⚙️ | **Settings** | Choose your region and manage your account |
| 🛟 | **Graceful fallback** | If recommendations fail, Home still loads with a fallback row instead of an error |

## 🧠 How It Works

```mermaid
flowchart LR
    U([👤 Listener]) --> CF[CloudFront + S3<br/>React web app]
    U -- log in --> COG[Cognito]
    CF -- JWT --> API[API Gateway<br/>HTTP API]
    API --> APIL[API Lambda]
    API --> ING[Ingest Lambda]
    APIL <--> DDB[(DynamoDB<br/>single table)]
    ING --> SNS[SNS<br/>events topic]
    SNS --> HOT[SQS hot queue]
    SNS --> COLD[SQS cold queue]
    HOT --> PROC[Processor Lambda<br/>progress + trending]
    PROC --> DDB
    COLD --> ARCH[Archiver Lambda]
    ARCH --> S3L[(S3 data lake<br/>gzipped JSON Lines)]
    S3L --> ATH[Glue + Athena]
    ATH --> SFN[Step Functions<br/>recs job]
    SFN --> DDB
    SIM[EC2 simulator<br/>synthetic listeners] --> API
```

**In plain words:**

1. **The web app** is a React site stored in a private S3 bucket and served worldwide by CloudFront.
2. **Login** goes through Amazon Cognito. Every API call carries a token that API Gateway checks before anything runs.
3. **Reading data** (shows, Home rows, trending, your progress) goes to one API Lambda that reads a single DynamoDB table.
4. **Writing events** goes to an Ingest Lambda. It validates each event and publishes it to an SNS topic.
5. **SNS fans out** each event to two SQS queues:
   - the **hot queue** feeds a processor that saves your position and updates trending counts within seconds
   - the **cold queue** feeds an archiver that writes events to the S3 data lake
6. **Batch recommendations:** a Step Functions job runs Athena SQL over the lake and writes "Because you listened to…" rows back to DynamoDB.
7. **A simulator** on a small EC2 instance plays the role of hundreds of listeners, so we can load test the pipeline.
8. **CloudWatch** dashboards and alarms watch the whole thing and send an alert when something breaks.

## 🛠️ Tech Stack

| Layer | Tools |
|---|---|
| **Frontend** | React 18, Vite 5, TypeScript, Tailwind CSS v4, lucide-react icons, react-oidc-context |
| **Auth** | Amazon Cognito (managed login, code + PKCE, JWT) |
| **API** | Amazon API Gateway HTTP API, AWS Lambda (Python 3.12, arm64) |
| **Database** | Amazon DynamoDB (single-table design) |
| **Streaming** | Amazon SNS fan-out to Amazon SQS hot and cold queues |
| **Data lake and analytics** | Amazon S3, AWS Glue Data Catalog, Amazon Athena |
| **Recommendations** | AWS Step Functions + Athena SQL |
| **Hosting** | Amazon S3 + Amazon CloudFront with Origin Access Control |
| **Monitoring** | Amazon CloudWatch dashboards, metrics and alarms |
| **Load testing** | Amazon EC2 simulator, AWS Systems Manager Parameter Store |
| **Infrastructure as code** | AWS CDK v2 (Python) |
| **CI** | GitHub Actions (lint, unit tests, CDK synth on every PR) |
| **Data source** | [Podcast Index](https://podcastindex.org) (48 shows, 958 episodes, 8 genres) |

## 📊 Results

We set ten success criteria at the start of the project and measured all of them in production. **All ten pass.** Full numbers are in [docs/results.md](docs/results.md).

| # | What we tested | Result | |
|---|---|---|:---:|
| S1 | Five real users can sign up, log in and play | 5 / 5 users | ✅ |
| S2 | Resume on another device is fast | p95 625 ms | ✅ |
| S3 | Saved positions and play counts are exact | 0 wrong, 0 double counts in 10,000 events | ✅ |
| S4 | The pipeline handles heavy load | 500 events/s for 10 min, 300,000 sent and 300,000 stored | ✅ |
| S5 | Hot path and data lake agree | 0.0 % difference | ✅ |
| S6 | Home loads quickly under load | p95 100 ms, 0 % errors | ✅ |
| S7 | Users get personalized recommendations | 100 / 100 users | ✅ |
| S8 | Home survives a recommendations failure | 0 server errors | ✅ |
| S9 | Monitoring catches problems fast | Alert in 41 s | ✅ |
| S10 | It stays cheap and quick to deploy | About $3.40 for the semester, full deploy in 8 min 49 s | ✅ |

## 💰 Built to Cost Almost Nothing

Earshot is split into two CloudFormation stacks:

- **Base stack:** website, login, API, database and data lake. It costs about **$0 when idle** because everything is serverless and pay-per-use.
- **Pipeline stack:** queue triggers and the EC2 simulator. These bill by the hour, so we turn them on only for demos and tests with `make pipeline-up` and off with `make pipeline-down` (about 3 minutes).

## 📁 Project Structure

```
earshot-podcast-streaming/
├── web/              React + TypeScript frontend
├── services/         Lambda code (api, ingest, processor, archiver, recs_writer, shared)
├── infra/            AWS CDK app (constructs + base and pipeline stacks)
├── simulator/        Synthetic listener bots for load testing
├── athena/           SQL for trending checks, popularity and recommendations
├── contracts/        Sample API responses and the podcast catalog
├── scripts/          Helper scripts (catalog, feature flags, sim bot)
├── tests/            Unit, acceptance (S1–S10) and load tests
└── docs/             Requirements, results and AI usage notes
```

## 💻 Run It Yourself

**You need:** Python 3.12, Node 22+, AWS CLI v2 (region `us-east-1`), the AWS CDK CLI and `make`. On Windows, use WSL. No local setup? Open the repo in **GitHub Codespaces**.

**Try the frontend with mock data (no AWS needed):**

```bash
cd web
npm install
VITE_USE_MOCKS=true npm run dev     # open http://localhost:5173
```

**Build and test:**

```bash
python3.12 -m venv .venv && source .venv/bin/activate
make install          # Python dependencies
make lint             # quick error check
make test             # unit tests, including a CDK synth check
```

**Deploy to your own AWS account** (stage = your first name in lowercase). Set up an AWS Budgets alert first.

```bash
make bootstrap     STAGE=<you>   # once per account
make deploy-base   STAGE=<you>   # website, login, API, database (about $0 idle)
make pipeline-up   STAGE=<you>   # live pipeline + simulator (billed hourly)
make pipeline-down STAGE=<you>   # always run this when you are done
```

Run `make help` to see every command. Team rules, contracts and prod deploy steps are in [CONTEXT.md](CONTEXT.md), and task status is in [TRACKER.md](TRACKER.md).

## 👥 Team

| Role | Member | Area |
|---|---|---|
| M1 | [Tanishqa](https://github.com/tanishqa14) | Frontend & Auth |
| M2 | [Sankha](https://github.com/SankhaS) | API & Catalog |
| M3 | [Bhargav](https://github.com/sbhargav0620-ui) | Ingest & Simulator |
| M4 | [Josh Gonsalves](https://github.com/josh-gonsalves) | Real-time Processing |
| M5 | [Badhri](https://github.com/BadhriSrikanth) | Data Lake & Recommendations |
| M6 | [Shreevatsa](https://github.com/Shreevatsa123) | Platform, Monitoring & Testing |

## 🙏 Acknowledgements

- **MSML 650 Cloud Computing, Fall 2026**, University of Maryland
- **[Podcast Index](https://podcastindex.org)** for the open podcast catalog
- Podcast artwork and audio belong to their publishers and are streamed from their public feeds
- AI tools we used are listed in [docs/ai-usage.md](docs/ai-usage.md)

---

<div align="center">

**EARSHOT** Every story, within earshot.

Made with ❤️ by Team Earshot · © 2026

</div>
