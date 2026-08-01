<div align="right">
  <a href="README.md">🇺🇸 English</a> | <strong>🇷🇺 Русский</strong>
</div>
<div align="center">
  <h1>🏥 Мониторинг Талонов в Поликлинику</h1>
  <p><strong>Telegram-бот и парсер для отслеживания талонов к врачам с мгновенными уведомлениями.</strong></p>
  
  [![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python&logoColor=white)](#)
  [![Vercel Serverless](https://img.shields.io/badge/Vercel-Serverless-black?style=flat&logo=vercel)](#)
  [![Telegram Bot](https://img.shields.io/badge/Aiogram-Telegram-2CA5E0?style=flat&logo=telegram)](#)
  [![License: Copyright](https://img.shields.io/badge/License-All_Rights_Reserved-red.svg)](LICENSE)

  <h3>🤖 <a href="https://t.me/Talon19Bot">Запустить бота</a></h3>
</div>

## 💡 Для чего это нужно?
Изначально я написал этот проект **для себя**, потому что устал вручную обновлять сайт **УЗ «19-я центральная районная поликлиника Первомайского района г. Минска»** в надежде поймать свободные талоны к нужным врачам. Этот бот автоматически парсит сайт поликлиники и присылает мгновенные пуш-уведомления в Telegram, как только появляется новый талон.

Проект спроектирован так, чтобы быть легким, надежным и работать абсолютно бесплатно на современной бессерверной (serverless) инфраструктуре.

---

## 🏗 Архитектура и Стек Технологий

Проект состоит из микросервисов, не требует выделенного сервера и не нуждается в постоянном обслуживании:

- **API и Админ-панель**: FastAPI + SQLAdmin, хостинг на **Vercel Serverless Functions**.
- **Telegram Бот**: Aiogram 3.x, работает через Webhooks на Vercel.
- **Сервис Парсинга (Scraper)**: Фоновый воркер, работающий через **GitHub Actions** (запускается каждые 5 минут).
- **База Данных**: PostgreSQL (на хостинге **Neon**) для хранения пользователей, подписок, врачей и истории логов.
- **Кэш**: Redis (на хостинге **Upstash**) для быстрого сравнения состояния (diff) и поиска только новых талонов.

---

## 🚀 Быстрый запуск (Serverless)

Самый быстрый способ развернуть бота — использовать связку Vercel + GitHub Actions.

### 1. Настройка БД и Кэша
1. Создайте PostgreSQL базу данных на [Neon](https://neon.tech/) и скопируйте `DATABASE_URL`.
2. Создайте Redis базу данных на [Upstash](https://upstash.com/) и скопируйте `REDIS_URL`.

### 2. Деплой API и Бота (Vercel)
1. Сделайте форк (Fork) или клонируйте этот репозиторий.
2. Импортируйте проект в Vercel.
3. В разделе **Environment Variables** (Переменные окружения) в Vercel добавьте:
   - `DATABASE_URL` (URL базы Neon)
   - `REDIS_URL` (URL базы Upstash Redis)
   - `BOT_TOKEN` (Токен Telegram-бота, полученный у [@BotFather](https://t.me/botfather))
4. Нажмите Deploy! Админ-панель будет доступна по адресу `https://<ваш-домен-vercel>/admin`.

### 3. Настройка Парсера (GitHub Actions)
1. Откройте ваш репозиторий на GitHub -> **Settings** -> **Secrets and variables** -> **Actions**.
2. Добавьте следующие **Repository Secrets**:
   - `DATABASE_URL`
   - `REDIS_URL`
   - `BOT_TOKEN`
3. Парсер будет автоматически запускаться каждые 5 минут. Вы также можете запустить его вручную на вкладке **Actions**.

---

## 🛠 Локальная Разработка

```bash
# Клонировать репозиторий
git clone https://github.com/AI-Nikitka93/clinic-bot-19pol.git
cd clinic-bot-19pol

# Создать виртуальное окружение и установить зависимости
python -m venv .venv
# Для Windows: .venv\Scripts\activate
# Для Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt

# Или, если используете uv:
# uv sync

# Скопировать шаблон env и заполнить его
cp .env.example .env

# Применить миграции базы данных
alembic upgrade head

# Запустить API сервер локально
uvicorn app.main:app --reload
```

---

## 🤝 Вклад в проект
Нашли баг или хотите улучшить парсер? Открывайте Pull Request! 
Инструкции по разработке и настройке смотрите в [CONTRIBUTING.md](CONTRIBUTING.md).

---

## 🛡️ Безопасность
Информацию об уязвимостях и защите смотрите в нашей [Политике Безопасности](SECURITY.md).

## 📄 Лицензия
Copyright (c) 2026 AI-Nikitka93. **Все права защищены (All Rights Reserved).**
Этот проект НЕ является open-source. Запрещается копировать, изменять или распространять этот код без явного разрешения автора.
