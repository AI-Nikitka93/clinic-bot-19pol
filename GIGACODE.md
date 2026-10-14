# GIGACODE.md: Canonical Machine-Contour Manifest

> **System Ecosystem**: GitVerse / GigaCode Machine-Contour Specification  
> **Repository**: `m:\Projects\Bot\19pol`  
> **Target Environment**: Python 3.12 | FastAPI | Aiogram 3 | SQLAlchemy 2.0 Async | Upstash Redis | Vercel Serverless & Cloud HA  
> **Compliance Version**: 1.0.0 (Production Canonical)

---

## 1. Project Overview

The **Clinic Ticket Monitoring System** (`19pol`) is an enterprise-grade, high-availability, zero-maintenance ($0/month) monitoring and notification platform designed to track appointment schedules and ticket availability at the **19th Central District Polyclinic of Minsk** (`http://self.19crp.by:8028/ticket/`).

### Core Value Proposition
- Eliminates the need for manual, tedious schedule checks by patients, elderly individuals, and family caregivers.
- Detects appointment openings in real-time, including:
  - Newly scheduled appointments released by the clinic administration.
  - Released/freed tickets resulting from patient cancellations.
  - Schedule alterations (rescheduled slots, doctor status updates).
- Delivers instant push notifications via Telegram Bot to subscribed users filtered by specialty, individual doctor, date range, and time preference.

### Infrastructure & Technology Topology
- **API & Webhook Ingestion**: [FastAPI](file:///m:/Projects/Bot/19pol/app/api/main.py) running on Vercel Serverless Functions for ephemeral, autoscaling, zero-cost HTTP handling.
- **Telegram Bot Engine**: [Aiogram 3](file:///m:/Projects/Bot/19pol/app/bot/main.py) leveraging webhooks with cryptographic secret-token validation (`X-Telegram-Bot-Api-Secret-Token`).
- **Persistence Layer**: [SQLAlchemy 2.0 Async](file:///m:/Projects/Bot/19pol/app/core/database.py) using `AsyncSession` and `NullPool` (optimized for serverless PostgreSQL connections via Neon).
- **Schema Evolution**: [Alembic](file:///m:/Projects/Bot/19pol/alembic/env.py) managing asynchronous migrations with SQLite test compatibility and strict zero-data-loss policies.
- **State & Differential Caching**: [Upstash Redis](file:///m:/Projects/Bot/19pol/app/scraper/tasks.py) utilizing REST/Redis-py protocols for atomic state-diffing, 6-hour alert deduplication, and distributed synchronization.
- **Scraper & Proxy Fabric**: Asynchronous scraping pipeline ([`app/scraper/parser.py`](file:///m:/Projects/Bot/19pol/app/scraper/parser.py)) featuring SSRF validation, multi-tier proxy failover (Cloudflare WARP via Wireproxy, GitHub proxy mirrors, direct-first execution), and `asyncio.Semaphore` throttling.
- **Administration & Observability**: [SQLAdmin](file:///m:/Projects/Bot/19pol/app/api/admin.py) with session-based authentication backend, operational audit logs, and integrated health checks (`/health`).

---

## 2. Architecture Rules

The repository strictly enforces **Clean Architecture** principles, maintaining decoupled boundaries between presentation, domain, persistence, and external integration layers.

```
┌─────────────────────────────────────────────────────────────────┐
│                    Presentation Layer                           │
│   FastAPI Webhook (/api/webhook)  │  SQLAdmin Admin Panel       │
│   Aiogram 3 Routers & Handlers    │  Cron Triggers (/api/cron)  │
└────────────────┬───────────────────────────────┬────────────────┘
                 │                               │
┌────────────────▼───────────────────────────────▼────────────────┐
│                     Domain & State Layer                        │
│   FSM Contexts (SubscriptionFlow) │  Notification Differ        │
│   In-Memory Menu TTL Cache        │  Deduplication Engine       │
└────────────────┬───────────────────────────────┬────────────────┘
                 │                               │
┌────────────────▼───────────────────────────────▼────────────────┐
│                  Persistence & Storage Layer                    │
│   SQLAlchemy 2.0 Declarative Mapped Models (AsyncSession)       │
│   Neon Serverless PostgreSQL (NullPool)  │  Upstash Redis Cache │
└────────────────────────────────┬────────────────────────────────┘
                                 │
┌────────────────────────────────▼────────────────────────────────┐
│                   External Integration Layer                    │
│   19CRP Portal (HTTPX AsyncClient + Semaphore Concurrency)      │
│   Wireproxy / WARP Tunnel / Proxy Pool Fallback Engine          │
│   Telegram Bot API Push Gateway                                 │
└─────────────────────────────────────────────────────────────────┘
```

### Architectural Invariants & Layer Boundaries

1. **Presentation Layer (`app/api/`, `app/bot/`)**:
   - `app/api/main.py`: Handles HTTP routing, health checks, cron triggers, and receives Telegram webhook updates. Webhook responses (`/api/webhook`) **MUST** return `HTTP 200 {"ok": True}` in under **1500 ms** to prevent Telegram delivery retries.
   - `app/bot/handlers/`: Contains isolated routers (`base.py`, `subscription.py`, `info.py`). Handlers must only process user interactions, validate state, and delegate data operations to the persistence layer.
   - Handlers **MUST NEVER** execute raw scraping or heavy computation directly inside the request loop.

2. **Persistence & Domain Layer (`app/models/`, `app/core/`)**:
   - All database access **MUST** pass through `AsyncSessionLocal()` via `async with AsyncSessionLocal() as session:`.
   - Models are defined using SQLAlchemy 2.0 `Mapped[...]` and `mapped_column(...)`.
   - The engine utilizes `poolclass=NullPool` to prevent pool starvation across ephemeral serverless executions on Vercel.
   - Direct SQL queries bypassing ORM models are strictly forbidden. Parameterized queries or type-safe SQLAlchemy select constructs must be used exclusively.

3. **Scraper & Networking Boundary (`app/scraper/`)**:
   - Web scraping is encapsulated within `parser.py` and orchestrated via `tasks.py`.
   - The scraper employs a **Direct-First** strategy: attempts a direct request (8.0s timeout) before triggering the multi-tiered proxy fallback engine.
   - Throttling: Network concurrency is bounded via `asyncio.Semaphore(8)` to protect clinic servers from denial-of-service conditions.
   - SSRF Protection: All scraped URLs must be strictly validated to start with `http://self.19crp.by:8028/ticket/`. Any foreign host is discarded immediately.

4. **State Diffing & Cache Architecture (`Upstash Redis` & `In-Memory`)**:
   - `MenuCache` (`app/bot/cache.py`): In-memory TTL cache delivering bot keyboard responses in `< 1ms` without querying PostgreSQL.
   - Redis diffing: Scraper downloads schedule snapshots, parses tickets into structured JSON, and compares against the previous Redis hash snapshot (`schedule:snapshot`). Only differential state changes (New, Freed, Booked) trigger database updates and user notifications.

---

## 3. Coding Style & Conventions

All contributions to this repository must adhere to modern Python 3.12 paradigms and strict typing constraints.

### 1. Language & Typing Standards
- **Python Target**: Python 3.12 (`~=3.12.0`).
- **Strict Typing**: 100% of function signatures, coroutines, and class methods must have explicit type annotations for all arguments and return values.
  - Use Python 3.10+ native union syntax (`str | None`, `int | float`) instead of legacy `Optional` or `Union` where applicable.
  - Return types must never be omitted: use `-> None`, `-> bool`, `-> List[Dict[str, Any]]`.
- **SQLAlchemy 2.0 Typing**:
  ```python
  from sqlalchemy.orm import Mapped, mapped_column, relationship
  from sqlalchemy import BigInteger, String, ForeignKey

  class Example(Base):
      __tablename__ = "examples"
      id: Mapped[int] = mapped_column(primary_key=True)
      telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
      title: Mapped[str | None] = mapped_column(String(255))
  ```

### 2. Code Quality & Formatting
- **Linter & Formatter**: Follow PEP8 and Ruff standard rules.
- **Maximum Line Length**: 100 characters.
- **Imports Sorting**: Standard library first, followed by third-party packages, followed by internal application modules. No wildcard imports (`from module import *`).
- **Event Loop Policy**:
  Windows systems require `WindowsSelectorEventLoopPolicy` to prevent `RuntimeError: Event loop is closed` on shutdown. All entry points and test configurations must account for this:
  ```python
  import sys, asyncio
  if sys.platform == "win32":
      asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
  ```

### 3. Documentation Requirements
- Public modules, classes, and coroutines must include structured docstrings explaining intent, arguments, return values, and potential exceptions.
- Code must be self-explanatory with descriptive naming conventions (`fetch_doctor_tickets`, `invalidate_specialties_cache`).

---

## 4. Library Matrix

The project enforces a curated list of dependencies locked via [`pyproject.toml`](file:///m:/Projects/Bot/19pol/pyproject.toml) and [`uv.lock`](file:///m:/Projects/Bot/19pol/uv.lock). Installing unauthorized packages or deprecated libraries is strictly prohibited.

### Permitted Production Stack
| Package | Version Constraint | Role & Purpose |
| :--- | :--- | :--- |
| `fastapi` | `*` | Primary ASGI Web Framework & Webhook Ingestion |
| `uvicorn` | `*` | ASGI Server Implementation |
| `aiogram` | `>=3.14.0` | Asynchronous Telegram Bot Framework (V3 Engine) |
| `sqlalchemy` | `>=2.0.0` | Next-gen Asynchronous ORM & SQL Toolkit |
| `psycopg[binary]` | `*` | Asynchronous PostgreSQL Driver (Psycopg 3 C-extensions) |
| `httpx` | `*` | Modern Asynchronous HTTP Client with Proxy Support |
| `beautifulsoup4` | `*` | Clinic HTML Parsing & Schedule Extraction |
| `upstash-redis` | `*` | Serverless HTTP/REST Redis Client |
| `pydantic` | `>=2.0.0` | Schema Validation & Data Serialization (V2 Core) |
| `pydantic-settings` | `*` | Strict Environment Configuration Management |
| `alembic` | `*` | Database Schema Migration Manager |
| `redis` | `*` | Asynchronous Redis Protocol Client (`redis.asyncio`) |
| `sqladmin` | `>=0.16.1` | Admin Dashboard Integration for SQLAlchemy |
| `itsdangerous` | `>=2.2.0` | Cryptographic Session Signing for Admin Auth |
| `jinja2` | `>=3.1.4` | Server-Side HTML Rendering Engine |
| `python-multipart` | `>=0.0.9` | Form Data Processing for Admin Authentication |

### Permitted Testing Stack (`[project.optional-dependencies].test`)
| Package | Role & Purpose |
| :--- | :--- |
| `pytest` | Test Runner & Execution Harness |
| `pytest-asyncio` | Async Coroutine Testing Extension |
| `respx` | Declarative HTTP Request Mocking for HTTPX |
| `aiosqlite` | Asynchronous SQLite Driver for Isolated Testing |
| `faker` | Deterministic Fixture & Synthetic Data Generation |

### Forbidden Legacy Packages & Anti-Patterns
- ❌ **`telebot` / `pyTelegramBotAPI`**: Obsolete, synchronous, violates Aiogram 3 architecture.
- ❌ **`python-telegram-bot`**: Incompatible ecosystem; does not integrate with Aiogram 3 dispatchers.
- ❌ **`requests` / `urllib3`**: Blocking synchronous HTTP clients; freezes the async event loop.
- ❌ **`psycopg2` / `psycopg2-binary`**: Synchronous PostgreSQL driver; incompatible with SQLAlchemy 2 async engine.
- ❌ **`databases`**: Deprecated third-party async wrapper; superseded by native SQLAlchemy 2.0 `async_engine`.
- ❌ **`peewee` / `tortoise-orm`**: Foreign ORMs; breaks unified Alembic migration pipeline.
- ❌ **`celery` / `rq`**: Heavyweight task queues requiring daemon brokers; breaks serverless zero-cost operational model.

---

## 5. Development Principles

### 1. Async-First Paradigm
Every operation involving network I/O, database access, caching, or file systems must be fully asynchronous. Never invoke blocking functions inside coroutines. All disk operations outside startup must utilize `aiofiles` or run in separate thread workers (`asyncio.to_thread`).

### 2. Test-Driven Development (TDD)
- No feature or bugfix is complete without automated test coverage in `tests/`.
- Fast, isolated test suite: tests utilize `sqlite+aiosqlite:///:memory:` with `StaticPool` to verify database logic in milliseconds without requiring an external PostgreSQL instance.
- Mocking: External network calls to Telegram Bot API or the clinic portal must be deterministically mocked using `respx` and `unittest.mock`.

### 3. Idempotent State-Diffing
The scraper engine does not naively overwrite tickets or spam users on each run. It computes atomic diffs between subsequent runs:
- **NEW**: Ticket is observed for the first time. Insert record with status `available`, notify matching subscriptions.
- **FREED**: Ticket that was previously marked `booked` is detected again as free (appointment cancellation). Mark status `available`, issue urgent notification to matching subscribers.
- **BOOKED / VANISHED**: Ticket is no longer visible on the clinic site. Transition status to `booked`.
- **Deduplication Safeguard**: A 6-hour sliding window is tracked in Redis to suppress redundant notifications for identical appointment slots.

### 4. Zero-Maintenance Serverless ($0/mo Architecture)
- The production environment leverages free tiers across **Vercel** (Lambda API), **Neon** (PostgreSQL with auto-suspend), **Upstash** (Serverless Redis), and **GitHub Actions** (Scheduled Scraper Cron).
- Memory footprint is strictly controlled: the scraper process runs in `< 50 MB` RAM.
- Lambda auto-warming: A lightweight GET/HEAD endpoint (`/health`) is pinged every 5 minutes by the GitHub Actions workflow to eliminate cold start latencies.

---

## 6. Security Protocols

### 1. Secret Management & Zero-Leakage Policy
- **Absolute Prohibition**: API tokens, database connection URIs, and authentication passwords must **NEVER** be hardcoded in any commit or file.
- All configuration settings are read through `app.core.config.Settings` via `pydantic-settings`.
- Production Default Guard: If `ADMIN_SECRET == "change_me"`, `CRON_SECRET == "change_me"`, or `WEBHOOK_SECRET == "change_me"` in production, authentication must be denied and security warnings logged.
- The `.gitignore`, `.dockerignore`, and `.vercelignore` files must continuously prevent `.env*`, `.venv`, and `*.db` files from being tracked.

### 2. Russian CA & Schannel Compliance
- Medical and government platforms in Belarus and Russia (`.by`, `.ru`) frequently utilize regional and national certificate authorities (e.g. Russian Trusted Root CA / Минцифры, БелГИЭ, ГосСУОК).
- **Windows Subsystem**: Uses native Schannel certificate trust stores.
- **Linux / Docker Containers**: When connecting to secure Belarusian healthcare endpoints, certificates from the national root store (`ca-certificates`, `russian-trusted-root-ca.crt`) must be installed, or HTTPX must be provided a custom CA bundle path (`httpx.AsyncClient(verify=...)`).
- **HTTP Transport Security**: Where `http://self.19crp.by:8028/ticket/` operates over unencrypted HTTP, strict SSRF host verification must be maintained to reject forged redirect URLs.

### 3. Parameterized Queries & SQL Injection Mitigation
- String concatenation or f-strings in database queries are strictly prohibited (`f"SELECT * FROM tickets WHERE id={ticket_id}"` is a fatal security violation).
- All queries must use SQLAlchemy 2.0 statement builders:
  ```python
  stmt = select(Ticket).where(Ticket.id == ticket_id, Ticket.status == "available")
  result = await session.execute(stmt)
  ```

### 4. IDOR (Insecure Direct Object Reference) Prevention
- In Telegram callback interactions (e.g. deleting subscriptions), the server must **NEVER** trust user input blindly.
- Every mutation must cross-check the entity ownership against the authenticated Telegram ID:
  ```python
  stmt = select(Subscription).join(User).where(
      Subscription.id == sub_id,
      User.telegram_id == callback.from_user.id
  )
  ```

### 5. Webhook & Endpoint Cryptographic Verification
- `/api/webhook` validates the `X-Telegram-Bot-Api-Secret-Token` header.
- `/api/cron/scrape` validates `CRON_SECRET` via Bearer token or `X-Cron-Secret` header.

---

## 7. Agent Operational Boundaries

Autonomous AI agents, coding assistants, and subagents operating within this repository must adhere to the following strict boundaries:

### Permitted Actions
- Creating, updating, and executing unit and integration tests under `tests/`.
- Adding new feature endpoints, bot handlers, and keyboard markup following existing patterns.
- Creating forward-only Alembic migrations using `alembic revision --autogenerate`.
- Refactoring internal logic while maintaining 100% test pass rates across `pytest`.

### Forbidden Actions & Operational Guardrails
1. ❌ **Destructive Database Migrations Ban**:
   - **NEVER** run or generate migrations that drop tables, drop existing columns, or truncate production data without explicit user confirmation.
   - All schema changes must follow the **Expand and Contract** pattern (additive migrations first).
2. ❌ **Never Commit Secrets**:
   - Never write test tokens, private keys, or credentials into repository files.
3. ❌ **No In-Place Modification of Applied Migrations**:
   - Existing migration scripts in `alembic/versions/` that have already run on remote databases must remain immutable. Any schema amendment requires a new revision file.
4. ❌ **No Modification of Dependencies Without Authorization**:
   - Never upgrade major package versions in `pyproject.toml` without verifying downstream compatibility.
5. ❌ **Plan-Before-Act**:
   - Before executing code edits, the agent must formulate a concrete, verifiable implementation plan.
   - Run the full verification suite after every batch of modifications.

---

## 8. Verification & Test Commands

The repository is equipped with an automated verification suite that must be run before every deployment and after every functional change.

### 1. Test Suite Execution (Pytest)
```powershell
# Run the complete test suite
.\.venv\Scripts\python.exe -m pytest

# Run with verbose output and short traceback
.\.venv\Scripts\python.exe -m pytest -v --tb=short

# Run specific functional test suites
.\.venv\Scripts\python.exe -m pytest tests/test_qa.py
.\.venv\Scripts\python.exe -m pytest tests/test_migrations.py
.\.venv\Scripts\python.exe -m pytest tests/test_e2e_dialogue.py

# Run benchmark latency tests (< 1ms cache, < 800ms live scrape)
.\.venv\Scripts\python.exe -m pytest tests/test_benchmark_latency.py
```

### 2. Code Quality & Linting (Ruff)
```powershell
# Check code style, imports, and syntax
.\.venv\Scripts\python.exe -m ruff check app tests

# Run linter with automatic safe fixes
.\.venv\Scripts\python.exe -m ruff check --fix app tests

# Check formatting compliance
.\.venv\Scripts\python.exe -m ruff format --check app tests
```

### 3. Database Schema Verification (Alembic)
```powershell
# Check available migration heads
.\.venv\Scripts\alembic.exe heads

# Verify current database migration state
.\.venv\Scripts\alembic.exe current

# Verify full migration upgrade & downgrade cycle (in-memory SQLite)
.\.venv\Scripts\python.exe -m pytest tests/test_migrations.py -v

# Apply migrations to configured database
.\.venv\Scripts\alembic.exe upgrade head
```

---

## 9. Repository Directory Map

```
m:\Projects\Bot\19pol
│
├── .github/                        # CI/CD Automation
│   └── workflows/
│       ├── scraper.yml             # 5-minute scheduled scraper cron & Lambda warming
│       ├── test.yml                # Automated test runner workflow on pull request
│       └── vercel-deploy.yml       # Production deployment pipeline to Vercel
│
├── alembic/                        # Database Migration Engine
│   ├── env.py                      # Asynchronous migration environment setup
│   ├── script.py.mako              # Migration file generation template
│   └── versions/                   # Migration revision history chain
│       ├── 9d2282ffdfda_initial.py
│       ├── a5f38d7144d3_change_ticket_id_to_biginteger.py
│       ├── bf38cdea9f4b_add_performance_indices.py
│       └── 17f1821afd43_add_index_for_ticket_pagination.py
│
├── app/                            # Application Core Source Code
│   ├── __init__.py
│   ├── api/                        # HTTP & Webhook Delivery Endpoints
│   │   ├── __init__.py
│   │   ├── admin.py                # SQLAdmin views (User, Doctor, Ticket, Dashboard)
│   │   └── main.py                 # FastAPI application, webhook receiver, cron API
│   │
│   ├── bot/                        # Telegram Bot Engine (Aiogram 3)
│   │   ├── __init__.py
│   │   ├── cache.py                # High-speed in-memory TTL MenuCache (< 1ms)
│   │   ├── callbacks.py            # Pydantic callback data schemas (TalonListCB, etc.)
│   │   ├── formatters.py           # Telegram HTML notification and message formatters
│   │   ├── keyboards.py            # InlineKeyboardMarkup builders & paginators
│   │   ├── main.py                 # Bot instance and Dispatcher initialization
│   │   ├── state.py                # Finite State Machine states (SubscriptionFlow)
│   │   └── handlers/               # Route-specific Telegram event handlers
│   │       ├── __init__.py
│   │       ├── base.py             # /start, main menu, free tickets browser, live scrape
│   │       ├── info.py             # /info, clinic address, rules, online status badges
│   │       └── subscription.py     # Multi-step subscription creation and deletion
│   │
│   ├── core/                       # Core Configuration & Database Engine
│   │   ├── __init__.py
│   │   ├── config.py               # Pydantic Settings (DATABASE_URL, BOT_TOKEN, etc.)
│   │   └── database.py             # SQLAlchemy AsyncEngine, AsyncSessionLocal, Base
│   │
│   ├── models/                     # Declarative ORM Domain Models
│   │   ├── __init__.py
│   │   └── models.py               # User, Source, Specialty, Doctor, Ticket, Subscription, HistoryLog
│   │
│   ├── scraper/                    # Scraping, Parsing & Proxy Engine
│   │   ├── __init__.py
│   │   ├── parser.py               # HTML scraping logic, SSRF checks, ProxyManager
│   │   ├── proxy_manager.py        # Proxy pool failover interface
│   │   └── tasks.py                # State-diffing sync, ticket DB updates, notification dispatcher
│   │
│   └── templates/                  # Server-side HTML Templates
│       └── dashboard.html          # Custom SQLAdmin monitoring dashboard
│
├── Docs/                           # Architectural Documentation & Idea Specs
│   └── Idea.txt                    # Original problem statement and product vision
│
├── tests/                          # Automated Verification & Test Suite
│   ├── test_base_cache_and_live.py # In-memory cache hit tests and live scrape triggers
│   ├── test_benchmark_latency.py   # Latency benchmark guarantees (<1ms, <800ms)
│   ├── test_concurrent_scraper.py  # Semaphore throttling and concurrent task tests
│   ├── test_e2e_dialogue.py        # End-to-end bot dialogue flow and keyboard sizing
│   ├── test_info_and_statuses.py   # Info handler and clinic status badge verification
│   ├── test_migrations.py          # Complete Alembic migration upgrade/downgrade cycles
│   ├── test_qa.py                  # Comprehensive security, SSRF, IDOR, and parser tests
│   └── test_scrape.py              # Single doctor scraping and parser accuracy tests
│
├── .env.example                    # Template for required environment variables
├── alembic.ini                     # Alembic configuration file
├── amvera.yml                      # Amvera Cloud deployment descriptor for HA daemon
├── Dockerfile                      # Container definition for standalone scraper daemon
├── MASTER_TODO.md                  # Comprehensive task tracking and release gates
├── PROJECT_HISTORY.md              # Historical log of architectural decisions
├── pyproject.toml                  # Authoritative project manifest and dependency specs
├── README.md                       # English project documentation and architecture guide
├── README.ru.md                    # Russian project documentation and architecture guide
├── requirements.txt                # Production dependency list for deployment platforms
├── SECURITY.md                     # Security reporting policy and supply chain controls
└── vercel.json                     # Vercel Serverless Function routing configuration
```

---

## 10. Prohibited Patterns & Anti-Cases

To guarantee high performance, security, and stability across serverless and async runtimes, developers and agents must strictly avoid the following code anti-patterns:

### 1. Blocking Synchronous Calls inside Coroutines
```python
# ❌ WRONG: Blocks the entire asyncio event loop for all users
import time, requests

async def handle_request():
    time.sleep(2)
    resp = requests.get("http://self.19crp.by:8028/ticket/")
    return resp.text

# ✅ CORRECT: Non-blocking asynchronous execution
import asyncio, httpx

async def handle_request():
    await asyncio.sleep(2)
    async with httpx.AsyncClient(timeout=8.0) as client:
        resp = await client.get("http://self.19crp.by:8028/ticket/")
        return resp.text
```

### 2. SQL String Formatting instead of Parameterized ORM
```python
# ❌ WRONG: Direct SQL interpolation vulnerable to SQL injection
async def get_user_tickets(doc_id: int):
    raw_query = f"SELECT * FROM tickets WHERE doctor_id = {doc_id} AND status = 'available'"
    return await session.execute(text(raw_query))

# ✅ CORRECT: Type-safe, parameterized SQLAlchemy 2.0 query
async def get_user_tickets(doc_id: int):
    stmt = (
        select(Ticket)
        .where(Ticket.doctor_id == doc_id, Ticket.status == "available")
        .order_by(Ticket.date, Ticket.time)
    )
    result = await session.execute(stmt)
    return result.scalars().all()
```

### 3. Insecure Object Deletion (IDOR Vulnerability)
```python
# ❌ WRONG: Deletes subscription using solely the client-supplied ID
@router.callback_query(F.data.startswith("delsub_"))
async def del_sub_unsafe(cb: types.CallbackQuery):
    sub_id = int(cb.data.split("_")[1])
    async with AsyncSessionLocal() as session:
        sub = await session.get(Subscription, sub_id)
        await session.delete(sub)
        await session.commit()

# ✅ CORRECT: Strictly validates ownership against the Telegram user ID
@router.callback_query(F.data.startswith("delsub_"))
async def del_sub_safe(cb: types.CallbackQuery):
    sub_id = int(cb.data.split("_")[1])
    async with AsyncSessionLocal() as session:
        stmt = (
            select(Subscription)
            .join(User)
            .where(Subscription.id == sub_id, User.telegram_id == cb.from_user.id)
        )
        sub = (await session.execute(stmt)).scalar_one_or_none()
        if not sub:
            await cb.answer("Ошибка: подписка не найдена или нет прав", show_alert=True)
            return
        await session.delete(sub)
        await session.commit()
        await cb.answer("Подписка удалена")
```

### 4. Heavy Synchronous Execution inside Webhook Endpoint
```python
# ❌ WRONG: Long-running task blocks Telegram HTTP response past 1500ms
@app.post("/api/webhook")
async def telegram_webhook_wrong(request: Request):
    update_data = await request.json()
    await scrape_all_tickets()  # Takes 15 seconds, Telegram drops connection & retries!
    return {"ok": True}

# ✅ CORRECT: Quick acknowledgment with deferred processing
@app.post("/api/webhook")
async def telegram_webhook_correct(request: Request, bg_tasks: BackgroundTasks):
    update_data = await request.json()
    update = Update.model_validate(update_data, context={"bot": bot})
    await dp.feed_webhook_update(bot, update)
    return {"ok": True}
```

### 5. Excessive Telegram Callback Data (>64 bytes limit)
```python
# ❌ WRONG: Exceeds Telegram's 64-byte callback_data boundary, causing TelegramAPIError
InlineKeyboardButton(
    text="Выбрать",
    callback_data=f"doctor_subscription_select_specialty_{spec_id}_doctor_{doc_id}_date_{date_str}"
)

# ✅ CORRECT: Compact Pydantic / short-prefix callback structure
# app/bot/callbacks.py -> TalonListCB(action="doc", d=doc_id, p=1).pack()
InlineKeyboardButton(
    text="Выбрать",
    callback_data=f"doc_{doc_id}"  # Well within the 64-byte limit
)
```

### 6. Leaking Database Connection Pool in Serverless Runtime
```python
# ❌ WRONG: Default connection pool exhausts database connections in serverless functions
engine = create_async_engine(settings.DATABASE_URL, pool_size=20, max_overflow=10)

# ✅ CORRECT: NullPool releases connection immediately after session close
from sqlalchemy import NullPool
engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
```

### 7. Unbounded Scraper Concurrency
```python
# ❌ WRONG: Fires 100 concurrent requests, triggering clinic IP block or rate-limit
results = await asyncio.gather(*(fetch_doctor(d) for d in all_doctors))

# ✅ CORRECT: Bound concurrency using asyncio.Semaphore
sem = asyncio.Semaphore(8)

async def bounded_fetch(doctor):
    async with sem:
        return await fetch_doctor(doctor)

results = await asyncio.gather(*(bounded_fetch(d) for d in all_doctors))
```

---

*This canonical document governs all development, automated refactoring, and AI agent execution for the `19pol` project. Any divergence from these rules requires an architectural review and test validation.*
