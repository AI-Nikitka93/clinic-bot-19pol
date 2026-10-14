<div align="right">
  <a href="README.md">🇷🇺 Русский</a> | <strong>🇺🇸 English</strong>
</div>
<div align="center">
  <h1>🏥 Clinic Ticket Monitor</h1>
  <p><strong>Zero-maintenance Telegram bot & background scraper for instant clinic appointment notifications.</strong></p>
  
  [![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python&logoColor=white)](#)
  [![GitVerse](https://img.shields.io/badge/GitVerse-clinic--bot--19pol-0052cc?style=flat&logo=git&logoColor=white)](https://gitverse.ru/ai_nikitka93/clinic-bot-19pol)
  [![Neon PostgreSQL](https://img.shields.io/badge/Neon-PostgreSQL-00e599?style=flat&logo=postgresql&logoColor=black)](#)
  [![Telegram Bot](https://img.shields.io/badge/Aiogram-Telegram-2CA5E0?style=flat&logo=telegram)](#)
  [![License](https://img.shields.io/badge/License-All_Rights_Reserved-red.svg)](LICENSE)

  <h3>🤖 <a href="https://t.me/Talon19Bot">Start the Bot (@Talon19Bot)</a></h3>
</div>

## 💡 Why This Exists?
I originally built this project **for myself** because I was tired of manually checking the website of the **19th Central District Polyclinic of Minsk** (УЗ «19-я центральная районная поликлиника Первомайского района г. Минска») for available tickets (талоны) to see specific doctors. This bot automates the scraping process and sends instant Telegram push notifications the moment a new ticket becomes available.

It is designed to be lightweight, robust, and runs entirely on modern serverless infrastructure.

---

## 🏗 Serverless Architecture & Data Flow

This project is a microservices-based monitoring system designed for high availability and **zero maintenance overhead**. 

```mermaid
flowchart TD
    User["User / Admin<br/>Telegram Client"]
    AdminWeb["Admin<br/>Web Browser"]

    subgraph Core["Core Application (FastAPI + Aiogram 3)"]
        API["FastAPI Webhook & REST API"]
        AdminUI["SQLAdmin Panel"]
        Bot["Aiogram 3 Telegram Bot"]
    end

    subgraph DataLayer["Cloud Data Storage"]
        Postgres[("Neon PostgreSQL<br/>Users, Subscriptions, History")]
        Redis[("Upstash Redis<br/>State Cache & Ticket Diffing")]
    end

    subgraph Worker["Background Scraper Daemon"]
        Scraper["Async Scraper Engine"]
        Proxy["Wireproxy / Cloudflare WARP / Proxy Pool"]
    end

    Clinic["19CRP Clinic Portal<br/>(self.19crp.by:8028)"]

    User --> Bot
    AdminWeb --> AdminUI
    API --> Bot
    Bot --> Postgres
    Bot --> Redis
    AdminUI --> Postgres

    Scraper --> Proxy
    Proxy --> Clinic
    Scraper --> Redis
    Scraper --> Postgres
    Scraper --> Bot
```

---

## 🧠 Engineering Highlights
- **State Management & Deduplication**: Fast diffing via Upstash Redis prevents duplicate push notifications.
- **Geoblocking Bypass**: Userspace Wireproxy / Cloudflare WARP tunnel bypasses regional IP restrictions without root privileges.
- **$0/Month Production Stack**: FastAPI + Aiogram 3 + Neon PostgreSQL + Upstash Redis.
