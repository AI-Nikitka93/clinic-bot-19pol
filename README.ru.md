<div align="right">
  <strong>🇷🇺 Русский</strong> | <a href="README.en.md">🇺🇸 English</a>
</div>

<div align="center">

# 🏥 Talon19Bot — Мониторинг талонов в поликлинику

**Автономная отказоустойчивая система мониторинга расписания 19-й центральной районной поликлиники г. Минска с обходом гео-блокировок, дифференциальным кэшем и мгновенными Telegram-уведомлениями.**

[![GitVerse](https://img.shields.io/badge/GitVerse-clinic--bot--19pol-0052cc?style=flat&logo=git&logoColor=white)](https://gitverse.ru/ai_nikitka93/clinic-bot-19pol)
[![CI/CD](https://img.shields.io/badge/CI%2FCD-.gitverse%2Fworkflows%2Fci.yml-brightgreen?style=flat&logo=githubactions&logoColor=white)](.gitverse/workflows/ci.yml)
[![Лицензия](https://img.shields.io/badge/Лицензия-All_Rights_Reserved-red.svg?style=flat)](/LICENSE)
[![GigaCode Ready](https://img.shields.io/badge/GigaCode-Ready-10b981?style=flat&logo=codefactor&logoColor=white)](/GIGACODE.md)
[![Безопасность](https://img.shields.io/badge/Безопасность-Sovereign_Verified-blue.svg?style=flat)](/.gitverse/SECURITY.md)
[![Git LFS Quota](https://img.shields.io/badge/Git_LFS_Quota-Pool_2GB_%7C_SSH_1GB-9333ea?style=flat)](#)

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python&logoColor=white)](#)
[![Aiogram 3](https://img.shields.io/badge/Aiogram-3.14+-2CA5E0?style=flat&logo=telegram&logoColor=white)](https://t.me/Talon19Bot)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat&logo=fastapi&logoColor=white)](#)
[![Neon PostgreSQL](https://img.shields.io/badge/Neon-PostgreSQL-00e599?style=flat&logo=postgresql&logoColor=black)](#)
[![Upstash Redis](https://img.shields.io/badge/Upstash-Redis-FF4438?style=flat&logo=redis&logoColor=white)](#)

### 🤖 [Запустить бота в Telegram: @Talon19Bot](https://t.me/Talon19Bot)

</div>

---

## 💡 О проекте за 60 секунд

**Talon19Bot** решает острую социальную проблему: запись к дефицитным врачам первичного и узкого звена (невролог, эндокринолог, кардиолог, терапевт, хирург, ЛОР) в **УЗ «19-я центральная районная поликлиника Первомайского района г. Минска»** (`self.19crp.by:8028`).

Вместо изнурительного ручного обновления страницы сайта каждые несколько минут в ожидании освободившегося времени, система непрерывно и в автоматическом режиме сканирует расписание поликлиники, выявляет новые слоты и отправляет персонализированные push-уведомления пациентам в течение нескольких секунд.

### ⚡ Ключевые преимущества
- ⏱ **Мгновенные оповещения**: доставка сообщения о появлении талона за 1–3 секунды после публикации.
- 🎯 **Умные фильтры**: подписка на конкретного врача, на всю специальность или просмотр доступных слотов онлайн с фильтрацией по датам («на сегодня», «на завтра», «на эту неделю»).
- 🛡 **Обход гео-блокировок**: прозрачное сетевое туннелирование через userspace-прокси (Wireproxy / Cloudflare WARP / динамический пул зеркал), открывающее доступ к порталу поликлиники из любого облачного контура.
- ⚡ **Zero-Duplication Engine**: in-memory сравнение снимков расписания в Redis исключает повторные уведомления об одном и том же талоне.
- 💰 **Бюджет $0/месяц**: архитектура рассчитана на эксплуатацию в serverless/free-tier окружениях без потери отказоустойчивости (Vercel, Neon, Upstash, GitHub Actions / Amvera).
- 🪶 **Экстремальная легковесность**: фоновый процесс парсинга оптимизирован и потребляет **< 45 МБ RAM**.

---

## 🏗 Архитектура системы и поток данных

Комплекс построен по принципу слабосвязанных асинхронных микросервисов:

```mermaid
flowchart TD
    subgraph Clients["Внешний контур пользователей"]
        User["Пациент / Пользователь<br/>(Telegram Client)"]
        AdminUser["Администратор системы<br/>(Веб-браузер)"]
    end

    subgraph CoreApp["Сервисное ядро системы (Python 3.12)"]
        API["FastAPI Web Gateway<br/>• Webhook /api/webhook<br/>• Cron Trigger /api/cron/scrape<br/>• Проверка здоровья /health"]
        BotEngine["Aiogram 3 Dispatcher<br/>• Инлайн-клавиатуры и меню<br/>• FSM сценарии подписки<br/>• Push-уведомления о талонах"]
        AdminPanel["SQLAdmin Dashboard<br/>• Управление каталогом врачей<br/>• Мониторинг подписок и логов<br/>• Сессионная аутентификация"]
    end

    subgraph DataStorage["Слой данных и состояний"]
        PostgresDB[("Neon PostgreSQL<br/>• Пользователи и подписки<br/>• Каталог врачей и специальностей<br/>• Персистентный журнал талонов")]
        RedisCache[("Upstash Redis Cache<br/>• In-memory Diff-сравнение состояний<br/>• Атомарная дедупликация алертов<br/>• Кэширование активных талонов")]
    end

    subgraph ScraperPipeline["Контур автономного мониторинга"]
        Scraper["Background Scraper Engine<br/>• Асинхронный сбор (httpx + BeautifulSoup4)<br/>• Контроль параллелизма (Semaphore)"]
        Tunnel["Userspace сетевой шлюз<br/>• Wireproxy / Cloudflare WARP<br/>• Динамический пул прокси-зеркал"]
    end

    ClinicPortal["Официальный портал поликлиники<br/>УЗ «19-я ЦРП г. Минска»<br/>(self.19crp.by:8028)"]

    User -->|"Команды, поиск талонов, подписка"| BotEngine
    BotEngine -->|"Мгновенные push-уведомления"| User
    AdminUser -->|"Администрирование (/admin)"| AdminPanel

    API -->|"Webhook Update"| BotEngine
    BotEngine -->|"Чтение и запись профилей"| PostgresDB
    BotEngine -->|"Быстрое чтение кэша слотов"| RedisCache
    AdminPanel -->|"CRUD операции"| PostgresDB

    Scraper -->|"1. Запрос расписания через защищенный туннель"| Tunnel
    Tunnel -->|"2. Обход гео-блокировки (BY/WARP IP)"| ClinicPortal
    ClinicPortal -->|"3. HTML-таблицы расписания и слотов"| Tunnel
    Tunnel -->|"4. Возврат HTML-ответов"| Scraper

    Scraper -->|"5. Вычисление дельты изменений (Diff)"| RedisCache
    Scraper -->|"6. Персистентное сохранение талонов"| PostgresDB
    Scraper -->|"7. Инициация рассылки новых слотов"| BotEngine
```

---

## 🧩 Разбор технологического стека

| Компонент | Технология | Роль в системе |
| --------- | ---------- | -------------- |
| **API & Webhook Gateway** | **FastAPI 0.115+** | Прием входящих Telegram Webhook событий, обработка внешних cron-триггеров `/api/cron/scrape` с авторизацией по токенам, эндпоинт liveness/readiness `/health`. |
| **Панель управления** | **SQLAdmin 0.16+** | Встроенная веб-панель администратора с сессионной авторизацией для просмотра пользователей, врачей, ручного управления талонами и аудита системных логов. |
| **Telegram Bot Core** | **Aiogram 3.14+** | Асинхронный движок бота: конечные автоматы (FSM), интерактивные инлайн-клавиатуры, форматирование талонов и рассылка уведомлений. |
| **Реляционная СУБД** | **Neon PostgreSQL** | Облачная бессерверная БД: надежное хранение каталога специальностей, врачей, активных подписок и истории записей через **SQLAlchemy 2.0 Async**. |
| **Быстрый кэш и стейт** | **Upstash Redis** | Высокоскоростной кэш снимков: атомарная дедупликация талонов, diff-движок выявления изменений без нагрузки на PostgreSQL, in-memory кэш списка специальностей (TTL 300с). |
| **Скрапер-демон** | **Async httpx + bs4** | Асинхронный сборщик страниц расписания с защитой от флуда через `asyncio.Semaphore(8)`, разбором HTML-разметки и нормализацией дат. |
| **Сетевой шлюз** | **Wireproxy / WARP** | Userspace SOCKS5/HTTP туннелирование трафика без привилегий суперпользователя (`CAP_NET_ADMIN`) для преодоления территориальной гео-блокировки сайта `19crp.by`. |

---

## 🧠 Инженерные вызовы и решения

> [!IMPORTANT]
> **1. Дифференциальный анализ и подавление спам-алертов**
> Сайт клиники при обновлении периодически пересоздает идентификаторы слотов или временно скрывает их при техническом сбое. Чтобы пользователи не получали повторные уведомления на один и тот же талон, реализован двухслойный контроль:
> 1. Свежий HTML-снимок сравнивается со слепком в **Upstash Redis** (хэш-мапа `doctor_id -> tickets`).
> 2. В БД **PostgreSQL** талоны переводятся в статус `archived` только при подтвержденном отсутствии в течение нескольких циклов опроса.

> [!NOTE]
> **2. Обход географической блокировки портала поликлиники**
> Веб-сервер поликлиники (`http://self.19crp.by:8028`) физически блокирует запросы с не-белорусских IP-адресов зарубежных хостингов (HTTP 403 Forbidden / Connect Timeout).
> Для стабильной работы из облаков реализована **Direct-First стратегия с прокси-фолбэком**:
> - Сначала выполняется быстрый прямой запрос с коротким таймаутом (8 сек).
> - При ошибке подключения или HTTP 403 скрапер мгновенно переключается на встроенный менеджер прокси (`ProxyManager`), использующий userspace-туннель (Wireproxy/WARP) или пул проверенных зеркал.

> [!TIP]
> **3. On-Demand Live Scraping (< 0.8с)**
> Если пользователь открывает карточку врача в боте, а данные по нему устарели более чем на 15 минут, система производит точечный on-demand сбор (`scrape_doctor_live`) конкретно для этого врача, возвращая свежее расписание в реальном времени.

---

## 🤖 Команды Telegram-бота

| Команда | Текстовая кнопка | Назначение |
| ------- | ---------------- | ---------- |
| `/start` | — | Запуск бота, приветствие, инициализация профиля пользователя и вывод главного меню. |
| `/subscribe` | `🩺 Создать подписку` | Интерактивный мастер выбора специальности и врача для оформления push-подписки. |
| `/subscriptions` | `📋 Мои подписки` | Просмотр списка активных подписок пользователя с возможностью выборочного удаления. |
| `/settings` | `⚙️ Настройки` | Персональные параметры уведомлений, фильтрация по дням и времени приема. |
| `/info` | `ℹ️ Как попасть к врачу / Справка` | Официальные контакты 19-й поликлиники, телефоны регистратуры, вызов врача на дом, правила записи. |
| `/restart` | `🔄 Перезапустить бота` | Мягкий сброс сессии FSM-диалога при застревании в сценариях. |
| `/help` | — | Подробное руководство по функциям мониторинга и часто задаваемые вопросы. |

---

## 🚀 Быстрый старт

### Системные требования
- **Python**: версия `3.12+`
- **PostgreSQL**: Neon Serverless или локальный экземпляр `PostgreSQL 15+`
- **Redis**: Upstash Redis или локальный сервер `Redis 7+`
- **Telegram Bot Token**: токен зарегистрированного бота от [@BotFather](https://t.me/BotFather)

---

### Вариант 1. Установка через `uv` (рекомендуемый способ)

[`uv`](https://github.com/astral-sh/uv) — современный сверхбыстрый менеджер пакетов для Python.

```bash
# 1. Клонирование репозитория
git clone https://gitverse.ru/ai_nikitka93/clinic-bot-19pol.git
cd clinic-bot-19pol

# 2. Создание виртуального окружения Python 3.12
uv venv
source .venv/bin/activate  # Для Windows (PowerShell): .venv\Scripts\Activate.ps1

# 3. Синхронизация зависимостей из uv.lock
uv sync
```

---

### Вариант 2. Установка через стандартный `pip`

```bash
# 1. Клонирование репозитория
git clone https://gitverse.ru/ai_nikitka93/clinic-bot-19pol.git
cd clinic-bot-19pol

# 2. Создание и активация venv
python -m venv .venv
source .venv/bin/activate  # Для Windows (PowerShell): .venv\Scripts\Activate.ps1

# 3. Установка пакетов
pip install --upgrade pip
pip install -r requirements.txt
```

---

### ⚙️ Настройка переменных окружения

Скопируйте файл-шаблон и заполните конфигурационные параметры:

```bash
cp .env.example .env
```

Параметры файла `.env`:

```ini
# Токен бота от Telegram @BotFather (обязательно)
BOT_TOKEN=123456789:ABCdefGhIJKlmNoPQRsTUVwxyZ

# URL подключения к базе данных PostgreSQL (Neon / локально)
DATABASE_URL=postgresql+psycopg://postgres:password@localhost:5432/clinic_db

# URL подключения к Redis (Upstash / локально)
REDIS_URL=redis://localhost:6379/0

# Публичный URL приложения для входящих вебхуков Telegram (опционально для локального polling)
WEBHOOK_URL=https://your-domain.com/api/webhook

# Секретный пароль для входа в веб-админку SQLAdmin (/admin)
ADMIN_SECRET=your_super_secret_admin_password

# Секретный токен для авторизации внешнего планировщика (/api/cron/scrape)
CRON_SECRET=your_cron_auth_secret_token

# Секретный токен валидации Telegram Webhook (X-Telegram-Bot-Api-Secret-Token)
WEBHOOK_SECRET=your_telegram_webhook_secret_token
```

---

### 🗄️ Применение миграций базы данных

Для развертывания таблиц структуры данных выполните миграции через Alembic:

```bash
alembic upgrade head
```

---

### ▶️ Локальный запуск сервисов

#### 1. Запуск Web API и панели администратора
```bash
uvicorn app.api.main:app --host 0.0.0.0 --port 8000 --reload
```
- **Панель управления**: доступна в браузере по адресу `http://localhost:8000/admin`
- **Проверка работоспособности**: `http://localhost:8000/health`

#### 2. Ручной запуск цикла сбора талонов (Scraper)
```bash
python -m app.scraper.tasks
```

#### 3. Триггер сбора через защищенный HTTP-эндпоинт
```bash
curl -X POST "http://localhost:8000/api/cron/scrape" \
     -H "x-cron-secret: your_cron_auth_secret_token"
```

---

### 🐳 Запуск через Docker

Сборка и запуск контейнера с передачей файла конфигурации:

```bash
# Сборка образа
docker build -t clinic-bot-19pol:latest .

# Запуск контейнера
docker run -d \
  --name clinic-bot-app \
  -p 8000:8000 \
  --env-file .env \
  --restart unless-stopped \
  clinic-bot-19pol:latest
```

---

## 🧪 Запуск автоматических тестов

В проекте настроен набор асинхронных интеграционных и юнит-тестов с мокированием сетевых вызовов:

```bash
# Запуск через uv
uv run pytest -v

# Либо через стандартный pytest
pytest -v
```

---

## 🛡️ Безопасность

Проект разработан с учетом строгих требований к защите конфиденциальных данных пациентов и стабильности инфраструктуры. Подробные регламенты и порядок информирования о выявленных уязвимостях описаны в документе [Политика Безопасности](/.gitverse/SECURITY.md).

---

## 📄 Лицензия

Copyright © 2026 AI-Nikitka93. **Все права защищены.**  
Данный проект является проприетарным программным обеспечением. Исходный код предоставляется исключительно в ознакомительных целях. Любое копирование, распространение, коммерческое использование или развертывание сторонних инстансов без письменного согласия правообладателя запрещено. Подробнее см. [LICENSE](/LICENSE).
