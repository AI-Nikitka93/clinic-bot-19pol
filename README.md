<div align="right">
  <strong>🇺🇸 English</strong> | <a href="README.ru.md">🇷🇺 Русский</a>
</div>
<div align="center">
  <h1>🏥 Clinic Ticket Monitor</h1>
  <p><strong>Telegram bot & scraper for monitoring clinic appointments and getting notified instantly.</strong></p>
  
  [![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python&logoColor=white)](#)
  [![Vercel Serverless](https://img.shields.io/badge/Vercel-Serverless-black?style=flat&logo=vercel)](#)
  [![Telegram Bot](https://img.shields.io/badge/Aiogram-Telegram-2CA5E0?style=flat&logo=telegram)](#)
  [![License: Copyright](https://img.shields.io/badge/License-All_Rights_Reserved-red.svg)](LICENSE)

  <h3>🤖 <a href="https://t.me/Talon19Bot">Start the Bot</a></h3>
</div>

## 💡 Why This Exists?
I originally built this project **for myself** because I was tired of manually checking the website of the **19th Central District Polyclinic of Minsk** (УЗ «19-я центральная районная поликлиника Первомайского района г. Минска») for available tickets (талоны) to see specific doctors. This bot automates the scraping process and sends instant Telegram push notifications the moment a new ticket becomes available.

It's designed to be lightweight, robust, and runs entirely on modern serverless infrastructure.

---

## 🏗 Architecture & Tech Stack

This project is a microservices-based monitoring system designed for high availability and zero maintenance overhead:

- **API & Admin Panel**: FastAPI + SQLAdmin, hosted on **Vercel Serverless Functions**.
- **Telegram Bot**: Aiogram 3.x, running via Webhooks on Vercel.
- **Scraper Service**: Background worker powered by **GitHub Actions** (runs every 5 mins).
- **Database**: PostgreSQL (hosted on **Neon**) for users, subscriptions, doctors, and history logs.
- **Cache**: Redis (hosted on **Upstash**) for state comparison and fast diffing to find new tickets.

---

## 🚀 Quickstart (Serverless Deployment)

The fastest way to run this is using the pre-configured Vercel + GitHub Actions setup.

### 1. Database & Cache Setup
1. Create a PostgreSQL database on [Neon](https://neon.tech/) and copy your `DATABASE_URL`.
2. Create a Redis database on [Upstash](https://upstash.com/) and copy your `REDIS_URL`.

### 2. Deploy API & Bot (Vercel)
1. Fork or clone this repository.
2. Import the project into Vercel.
3. In Vercel **Environment Variables**, add:
   - `DATABASE_URL` (Neon DB URL)
   - `REDIS_URL` (Upstash Redis URL)
   - `BOT_TOKEN` (Telegram Bot token from [@BotFather](https://t.me/botfather))
4. Deploy! The Admin Panel will be available at `https://<your-vercel-domain>/admin`.

### 3. Setup Scraper (GitHub Actions)
1. Go to your GitHub repository -> **Settings** -> **Secrets and variables** -> **Actions**.
2. Add the following **Repository Secrets**:
   - `DATABASE_URL`
   - `REDIS_URL`
   - `BOT_TOKEN`
3. The scraper will run automatically every 5 minutes. You can also trigger it manually in the **Actions** tab.

---

## 🛠 Local Development

```bash
# Clone the repo
git clone https://github.com/AI-Nikitka93/clinic-bot-19pol.git
cd clinic-bot-19pol

# Create virtual environment and install dependencies
python -m venv .venv
# On Windows: .venv\Scripts\activate
# On Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt

# Or if using uv:
# uv sync

# Copy env example and configure it
cp .env.example .env

# Run database migrations
alembic upgrade head

# Run the API server locally
uvicorn app.main:app --reload
```

---

## 🤝 Contributing
Found a bug or want to improve the scraper? PRs are welcome! 
See [CONTRIBUTING.md](CONTRIBUTING.md) for local setup and guidelines.

---

## 🛡️ Security
If you discover any security vulnerabilities, please refer to our [Security Policy](SECURITY.md).

## 📄 License
Copyright (c) 2026 AI-Nikitka93. **All Rights Reserved.**
This project is NOT open-source. You may not copy, modify, or distribute this code without explicit permission.
