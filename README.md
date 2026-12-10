<div align="center">

# 🎧 Earshot

### *Every story, within earshot.*

**A podcast streaming web app with a real-time analytics pipeline, built on AWS serverless services.**

[![Live App](https://img.shields.io/badge/Live_App-Open_Earshot-7c3aed?style=for-the-badge&logo=amazoncloudwatch&logoColor=white)](https://d3vq0hlmickrxd.cloudfront.net)
[![Demo Video](https://img.shields.io/badge/Demo-Watch_Video-a855f7?style=for-the-badge&logo=googledrive&logoColor=white)](https://drive.google.com/file/d/1R36x9MZE7ioVds6Bj6xgkhrE3uf6_Rbc/view?usp=sharing)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://react.dev)
[![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org)
[![AWS](https://img.shields.io/badge/AWS-Serverless-FF9900?style=for-the-badge&logo=amazonwebservices&logoColor=white)](https://aws.amazon.com)
[![AWS CDK](https://img.shields.io/badge/AWS_CDK-v2-232F3E?style=for-the-badge&logo=amazonwebservices&logoColor=white)](https://aws.amazon.com/cdk/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org)

**[🚀 Try it live](https://d3vq0hlmickrxd.cloudfront.net)** · **[🎬 Demo video](#-demo-video)** · **[📊 Results](docs/results.md)** · **[📐 Architecture](CONTEXT.md)** · **[📋 Requirements](docs/BRD.md)**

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

## 🎬 Demo Video

<div align="center">

<a href="https://drive.google.com/file/d/1R36x9MZE7ioVds6Bj6xgkhrE3uf6_Rbc/view?usp=sharing">
  <img src="https://drive.google.com/thumbnail?id=1R36x9MZE7ioVds6Bj6xgkhrE3uf6_Rbc&sz=w1000" width="720" alt="Earshot demo video. Click to watch on Google Drive">
</a>

**▶️ [Watch the full demo on Google Drive](https://drive.google.com/file/d/1R36x9MZE7ioVds6Bj6xgkhrE3uf6_Rbc/view?usp=sharing)**

</div>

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

---

<div align="center">

**EARSHOT** Every story, within earshot.

Made with ❤️ by Team Earshot · © 2026

</div>
