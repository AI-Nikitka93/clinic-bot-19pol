<div align="right">
  <strong>🇺🇸 English</strong> | <a href="README.ru.md">🇷🇺 Русский</a>
</div>
<div align="center">
  <h1>🏥 Clinic Ticket Monitor</h1>
  <p><strong>Zero-maintenance Telegram bot & background scraper for instant clinic appointment notifications.</strong></p>
  
  [![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python&logoColor=white)](#)
  [![Vercel Serverless](https://img.shields.io/badge/Vercel-Serverless-black?style=flat&logo=vercel)](#)
  [![Neon PostgreSQL](https://img.shields.io/badge/Neon-PostgreSQL-00e599?style=flat&logo=postgresql&logoColor=black)](#)
  [![Telegram Bot](https://img.shields.io/badge/Aiogram-Telegram-2CA5E0?style=flat&logo=telegram)](#)
  [![License: Copyright](https://img.shields.io/badge/License-All_Rights_Reserved-red.svg)](LICENSE)

  <h3>🤖 <a href="https://t.me/Talon19Bot">Start the Bot</a></h3>
</div>

## 💡 Why This Exists?
I originally built this project **for myself** because I was tired of manually checking the website of the **19th Central District Polyclinic of Minsk** (УЗ «19-я центральная районная поликлиника Первомайского района г. Минска») for available tickets (талоны) to see specific doctors. This bot automates the scraping process and sends instant Telegram push notifications the moment a new ticket becomes available.

It's designed to be lightweight, robust, and runs entirely on modern serverless infrastructure.

---

## 🏗 Serverless Architecture & Data Flow

This project is a microservices-based monitoring system designed for high availability and **zero maintenance overhead**. 

<details open>
<summary><strong>View System Architecture Diagram</strong></summary>
<br>

```mermaid
flowchart TD
    %% Styling Definitions
    classDef user fill:#2d3748,stroke:#a0aec0,stroke-width:2px,color:#fff
    classDef vercel fill:#000000,stroke:#e2e8f0,stroke-width:2px,color:#fff,rx:8px,ry:8px
    classDef neon fill:#00e599,stroke:#00a368,stroke-width:2px,color:#000,rx:8px,ry:8px
    classDef redis fill:#ff4d4f,stroke:#cf1322,stroke-width:2px,color:#fff,rx:8px,ry:8px
    classDef github fill:#24292e,stroke:#e1e4e8,stroke-width:2px,color:#fff,rx:8px,ry:8px
    classDef clinic fill:#3182ce,stroke:#2b6cb0,stroke-width:2px,color:#fff,rx:8px,ry:8px

    User([👤 User / Admin]):::user

    subgraph Core[Vercel Serverless Infrastructure]
        API[FastAPI & SQLAdmin Panel]:::vercel
        Bot[Aiogram 3 Telegram Bot Webhook]:::vercel
    end

    subgraph DataLayer[Cloud Data Storage]
        Postgres[(Neon PostgreSQL\nUsers & History)]:::neon
        Redis[(Upstash Redis\nState & Diff Cache)]:::redis
    end

    subgraph Worker[Background Jobs]
        Scraper[GitHub Actions Scraper\nRuns every 5 mins]:::github
    end

    Clinic((🏥 19CRP\nClinic Portal)):::clinic

    User -- "Manages bots & views logs" --> API
    User -- "Subscribes to notifications" --> Bot
    API -. "Reads/Writes" .-> Postgres
    Bot -. "Reads/Writes" .-> Postgres

    Scraper -- "1. Fetches tickets via VPN/Proxy" --> Clinic
    Scraper -- "2. Compares old vs new state" --> Redis
    Scraper -- "3. Triggers Webhook on changes" --> Bot
    Scraper -- "4. Logs events" --> Postgres
```
</details>

---

## 🧠 Engineering Challenges Overcome

> [!IMPORTANT]
> **State Management & Deduplication:** 
> Initially, the scraper would alert users multiple times for the same ticket. I engineered a robust state-diffing layer using **Upstash Redis**, which compares the fresh HTML scrape against the previously cached payload in memory. This decoupled the heavy diffing logic from the main SQL database, drastically improving speed.

> [!NOTE]
> **Network Geoblocking Bypass:**
> The clinic portal enforces strict geographic IP restrictions. To allow the GitHub Actions scraper to reach the portal, I implemented a userspace proxy layer (`wireproxy`) tunneling traffic through Cloudflare WARP. This successfully bypasses geoblocks without requiring `CAP_NET_ADMIN` privileges on the runners.

---

## 📊 Operational Excellence & Cost Engineering

> [!TIP]
> **$0/Month Production Setup**
> A primary goal of this architecture was ruthless cost efficiency. By orchestrating **Vercel Serverless Functions** (API), **Neon PostgreSQL** (Relational Data), **Upstash Redis** (Diffing Cache), and **GitHub Actions** (Background Cron), the entire system scales automatically and costs **$0 per month** to operate.
> Furthermore, the scraper daemon is optimized to consume less than ~40MB RAM.

---

## 🚀 Quickstart (Serverless Deployment)

<details>
<summary><strong>1. Database & Cache Setup</strong></summary>
<br>

1. Create a PostgreSQL database on [Neon](https://neon.tech/) and copy your `DATABASE_URL`.
2. Create a Redis database on [Upstash](https://upstash.com/) and copy your `REDIS_URL`.
</details>

<details>
<summary><strong>2. Vercel & GitHub Actions Configuration</strong></summary>
<br>

1. Fork or clone this repository.
2. Import the project into Vercel.
3. In Vercel **Environment Variables**, add `DATABASE_URL`, `REDIS_URL`, and `BOT_TOKEN`.
4. Deploy! The Admin Panel will be available at `https://<your-vercel-domain>/admin`.
5. Finally, go to your GitHub repository **Secrets**, add the same variables, and the scraper will automatically run every 5 minutes.
</details>

---

## 🛡️ Security
If you discover any security vulnerabilities, please refer to our [Security Policy](SECURITY.md).

## 📄 License
Copyright (c) 2026 AI-Nikitka93. **All Rights Reserved.**
This project is NOT open-source. You may not copy, modify, or distribute this code without explicit permission.
