<div align="right">
  <a href="README.md">🇺🇸 English</a> | <strong>🇷🇺 Русский</strong>
</div>
<div align="center">
  <h1>🏥 Мониторинг Талонов в Поликлинику</h1>
  <p><strong>Telegram-бот и background-парсер для отслеживания талонов к врачам с мгновенными уведомлениями. Не требует обслуживания.</strong></p>
  
  [![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python&logoColor=white)](#)
  [![Vercel Serverless](https://img.shields.io/badge/Vercel-Serverless-black?style=flat&logo=vercel)](#)
  [![Neon PostgreSQL](https://img.shields.io/badge/Neon-PostgreSQL-00e599?style=flat&logo=postgresql&logoColor=black)](#)
  [![Telegram Bot](https://img.shields.io/badge/Aiogram-Telegram-2CA5E0?style=flat&logo=telegram)](#)
  [![License: Copyright](https://img.shields.io/badge/License-All_Rights_Reserved-red.svg)](LICENSE)

  <h3>🤖 <a href="https://t.me/Talon19Bot">Запустить бота</a></h3>
</div>

## 💡 Для чего это нужно?
Изначально я создал этот проект **для себя**, потому что устал вручную проверять сайт **УЗ «19-я центральная районная поликлиника Первомайского района г. Минска»** на наличие свободных талонов к нужным врачам. Этот бот автоматизирует процесс парсинга и отправляет мгновенные push-уведомления в Telegram, как только появляется новый талон.

Система спроектирована как легковесная, надежная и полностью работает на современной serverless инфраструктуре.

---

## 🏗 Архитектура и Поток Данных (Serverless)

Этот проект представляет собой микросервисную систему мониторинга, спроектированную для высокой доступности и **нулевых затрат на обслуживание** (zero maintenance overhead).

<details open>
<summary><strong>Посмотреть схему архитектуры системы</strong></summary>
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

    User([👤 Пользователь / Админ]):::user

    subgraph Core[Vercel Serverless Инфраструктура]
        API[FastAPI & SQLAdmin Админка]:::vercel
        Bot[Aiogram 3 Telegram Bot Webhook]:::vercel
    end

    subgraph DataLayer[Облачные Базы Данных]
        Postgres[(Neon PostgreSQL\nПользователи и Логи)]:::neon
        Redis[(Upstash Redis\nКэш стейтов для Diff)]:::redis
    end

    subgraph Worker[Фоновые Задачи]
        Scraper[GitHub Actions Парсер\nЗапуск каждые 5 мин]:::github
    end

    Clinic((🏥 19CRP\nПортал Поликлиники)):::clinic

    User -- "Управляет ботом и смотрит логи" --> API
    User -- "Подписывается на уведомления" --> Bot
    API -. "Чтение/Запись" .-> Postgres
    Bot -. "Чтение/Запись" .-> Postgres

    Scraper -- "1. Загрузка талонов через VPN/Proxy" --> Clinic
    Scraper -- "2. Сравнение старого и нового состояния" --> Redis
    Scraper -- "3. Вызов Webhook при изменениях" --> Bot
    Scraper -- "4. Логирование событий" --> Postgres
```
</details>

---

## 🧠 Инженерные Вызовы и Решения (Challenges Overcome)

> [!IMPORTANT]
> **Управление Состоянием и Дедупликация (State Management):** 
> Изначально парсер отправлял пользователям уведомления по несколько раз для одного и того же талона. Я разработал надежный слой diff-анализа (сравнения состояний) с использованием **Upstash Redis**, который сравнивает свежий HTML-скрейпинг с предыдущим сохраненным в памяти стейтом. Это позволило отвязать тяжелую логику сравнения от основной SQL базы данных и кардинально улучшить скорость работы.

> [!NOTE]
> **Обход Сетевых Блокировок (Geoblocking Bypass):**
> Портал поликлиники имеет жесткие географические ограничения по IP. Чтобы фоновый воркер (GitHub Actions) мог получить доступ к порталу, я внедрил слой userspace-прокси (`wireproxy`), который туннелирует трафик через Cloudflare WARP. Это успешно обходит блокировки без необходимости получения прав `CAP_NET_ADMIN` на виртуальных машинах раннеров.

---

## 📊 Операционная Эффективность и Оптимизация Затрат

> [!TIP]
> **Продакшн инфраструктура за $0/Месяц**
> Одной из главных целей этой архитектуры была безжалостная оптимизация затрат. Путем оркестрации **Vercel Serverless Functions** (API), **Neon PostgreSQL** (Реляционные данные), **Upstash Redis** (Diff-кэш) и **GitHub Actions** (Фоновый Cron), вся система масштабируется автоматически и стоит **$0 в месяц**.
> Кроме того, демон парсера оптимизирован так, что потребляет менее ~40MB RAM.

---

## 🚀 Быстрый Старт (Serverless Деплой)

<details>
<summary><strong>1. Настройка Базы Данных и Кэша</strong></summary>
<br>

1. Создайте кластер PostgreSQL на [Neon](https://neon.tech/) и скопируйте ваш `DATABASE_URL`.
2. Создайте базу данных Redis на [Upstash](https://upstash.com/) и скопируйте ваш `REDIS_URL`.
</details>

<details>
<summary><strong>2. Конфигурация Vercel и GitHub Actions</strong></summary>
<br>

1. Сделайте Fork или клонируйте этот репозиторий.
2. Импортируйте проект в Vercel.
3. В разделе **Environment Variables** (Переменные окружения) в Vercel добавьте `DATABASE_URL`, `REDIS_URL` и `BOT_TOKEN`.
4. Сделайте Deploy! Админ-панель будет доступна по адресу `https://<ваш-домен-vercel>/admin`.
5. Наконец, зайдите в настройки вашего репозитория GitHub в раздел **Secrets**, добавьте те же переменные, и парсер начнет автоматически запускаться каждые 5 минут.
</details>

---

## 🛡️ Безопасность
Информацию об уязвимостях и защите смотрите в нашей [Политике Безопасности](SECURITY.md).

## 📄 Лицензия
Copyright (c) 2026 AI-Nikitka93. **Все права защищены.**
Этот проект НЕ является open-source. Копирование, модификация и распространение этого кода без явного разрешения запрещены.
