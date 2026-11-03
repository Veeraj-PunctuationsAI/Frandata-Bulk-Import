# Franchisee Import Tool — Backend API

A high-performance FastAPI application for bulk importing and validating franchisee data
against an existing MSSQL database, with AI-assisted matching, role-based review workflow,
and full audit trail.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────┐
│  FastAPI App  (app/main.py)                         │
│  ┌──────────┐ ┌──────────┐ ┌────────┐ ┌─────────┐  │
│  │  /auth   │ │ /imports │ │/review │ │ /audit  │  │
│  └──────────┘ └──────────┘ └────────┘ └─────────┘  │
│  ┌──────────────────────────────────────────────┐   │
│  │  /settings  (admin only)  /users (admin)     │   │
│  └──────────────────────────────────────────────┘   │
└───────────────┬─────────────────────────────────────┘
                │  enqueue
┌───────────────▼─────────────────────────────────────┐
│  Redis  (broker + result backend)                   │
└───────────────┬─────────────────────────────────────┘
                │  consume
┌───────────────▼─────────────────────────────────────┐
│  Celery Workers                                     │
│  • worker_import  – matching pipeline (5k chunks)  │
│  • worker_apply   – writes approved rows to DB     │
└───────────────┬─────────────────────────────────────┘
                │
┌───────────────▼─────────────────────────────────────┐
│  Azure SQL / MSSQL                                  │
│  fit_* tables (new)  +  existing franchisee tables  │
└─────────────────────────────────────────────────────┘
```

### Matching Pipeline (per row)
```
Incoming row
    │
    ├─► Exact FRUNS match?           → exact_match  (confidence 100)
    │
    ├─► Exact address match?         → exact_match  (confidence 100)
    │
    ├─► Normalized address match?    → normalized_match (confidence 98)
    │   (St→Street, IL→il, ZIP+4→5)
    │
    ├─► Fuzzy match ≥ threshold?     → fuzzy_match  (confidence = score)
    │   (rapidfuzz token_sort_ratio)
    │
    ├─► Fuzzy match < AI threshold?  → ai_resolved / need_review
    │   (LiteLLM Azure OpenAI gpt-4o)
    │
    └─► No match                     → new_record
```

---

## Project Structure

```
franchisee_import_tool/
├── app/
│   ├── main.py                    # FastAPI app factory + lifespan
│   ├── api/
│   │   └── v1/
│   │       ├── router.py          # Aggregates all routers
│   │       └── endpoints/
│   │           ├── auth.py        # POST /auth/login, GET /auth/me
│   │           ├── users.py       # CRUD users (admin only)
│   │           ├── imports.py     # Upload + batch management
│   │           ├── review.py      # Row-by-row review queue
│   │           ├── audit.py       # Logs, reporting, notifications
│   │           └── settings.py   # System settings + 45 rules (admin)
│   ├── core/
│   │   ├── config.py              # All settings via pydantic-settings
│   │   ├── security.py            # JWT + bcrypt
│   │   ├── dependencies.py        # FastAPI auth dependencies
│   │   └── logging.py             # structlog configuration
│   ├── db/
│   │   ├── session.py             # Async SQLAlchemy engine + Base
│   │   ├── seed.py                # Admin user + settings + 45 rules
│   │   ├── crud_user.py
│   │   ├── crud_import.py
│   │   └── crud_audit.py
│   ├── models/
│   │   ├── __init__.py            # All models (for Alembic)
│   │   ├── user.py                # fit_users
│   │   ├── import_batch.py        # fit_import_batches + fit_import_records
│   │   └── audit.py               # fit_change_logs, fit_decision_rules,
│   │                              # fit_system_settings
│   ├── schemas/
│   │   ├── auth.py
│   │   ├── user.py
│   │   ├── import_batch.py
│   │   └── audit.py
│   ├── services/
│   │   ├── storage.py             # Local ./uploads OR Azure Blob
│   │   ├── file_validator.py      # Column/row validation per file type
│   │   ├── matcher.py             # Exact / normalized / fuzzy matching
│   │   ├── ai_matcher.py          # LiteLLM Azure OpenAI matching
│   │   └── db_apply.py            # Writes approved rows to existing tables
│   └── tasks/
│       ├── celery_app.py          # Celery instance + config
│       └── import_tasks.py        # process_import_batch + apply_batch
├── alembic/
│   ├── env.py
│   └── versions/
├── tests/
│   ├── test_auth.py
│   ├── test_matcher.py
│   └── test_file_validator.py
├── .env.example
├── alembic.ini
├── docker-compose.yml
├── Dockerfile
├── pytest.ini
└── requirements.txt
```

---

## Tables Created (prefix: `fit_`)

| Table                   | Purpose                                    |
|-------------------------|--------------------------------------------|
| `fit_users`             | Auth, roles (uploader/reviewer/admin)      |
| `fit_import_batches`    | One row per uploaded file                  |
| `fit_import_records`    | One row per data row in file               |
| `fit_change_logs`       | Full audit trail of every action           |
| `fit_decision_rules`    | 45 configurable matching/routing rules     |
| `fit_system_settings`   | Fuzzy threshold, AI model, etc.            |

**Reads/writes your existing tables** (configured via settings):
- `franchisees` (unit addresses)
- `hq_addresses` (HQ records)
- `contacts` (contact updates)

---

## Quick Start

### 1. Copy and configure environment
```bash
cp .env.example .env
# Edit .env — set DB_SERVER, DB_NAME, DB_USER, DB_PASSWORD at minimum
# Set USE_LOCAL=true for local file storage (no Azure needed)
```

### 2. Start with Docker Compose (recommended)
```bash
docker-compose up --build
```
This starts:
- API at http://localhost:8000
- Celery import worker
- Celery apply worker
- Flower task monitor at http://localhost:5555

### 3. Or run locally
```bash
# Install dependencies
pip install -r requirements.txt

# Start Redis
docker run -d -p 6379:6379 redis:7-alpine

# Run Alembic migrations (first time)
alembic upgrade head

# Start API
uvicorn app.main:app --reload --port 8000

# Start Celery workers (separate terminals)
celery -A app.tasks.celery_app.celery_app worker -Q import --loglevel=info
celery -A app.tasks.celery_app.celery_app worker -Q apply --loglevel=info
# both run with single cmd
celery -A app.tasks.celery_app.celery_app worker -Q import,apply --loglevel=info --pool=solo
```

### 4. Default admin account
Auto-created on first startup:
- **Email:** `frann@punctuations.in`
- **Password:** `F!tAdm1n#2026`

> ⚠️ Change this password immediately after first login via PATCH `/api/v1/users/{id}`.

---

## API Endpoints

| Method | Path                                 | Roles                  | Description                        |
|--------|--------------------------------------|------------------------|------------------------------------|
| POST   | `/api/v1/auth/login`                | Public                 | Get JWT token                      |
| GET    | `/api/v1/auth/me`                   | All                    | Current user profile               |
| GET    | `/api/v1/users/`                    | Admin                  | List users                         |
| POST   | `/api/v1/users/`                    | Admin                  | Create user                        |
| PATCH  | `/api/v1/users/{id}`                | Admin                  | Update user role/status            |
| DELETE | `/api/v1/users/{id}`                | Admin                  | Deactivate user                    |
| POST   | `/api/v1/imports/upload`            | All                    | Upload CSV/Excel file              |
| GET    | `/api/v1/imports/`                  | All                    | List batches                       |
| GET    | `/api/v1/imports/{batch_id}`        | All                    | Get batch details                  |
| POST   | `/api/v1/imports/{batch_id}/apply`  | Reviewer, Admin        | Apply approved records to DB       |
| GET    | `/api/v1/imports/tasks/{id}/status` | All                    | Poll Celery task status            |
| GET    | `/api/v1/review/{batch_id}/queue`   | Reviewer, Admin        | Paginated review queue             |
| GET    | `/api/v1/review/{batch_id}/next`    | Reviewer, Admin        | Next pending record (fast flow)    |
| PATCH  | `/api/v1/review/records/{id}`       | Reviewer, Admin        | Approve/reject/edit single record  |
| POST   | `/api/v1/review/records/bulk`       | Reviewer, Admin        | Bulk approve/reject (max 500)      |
| POST   | `/api/v1/review/records/{id}/lock`  | Reviewer, Admin        | Lock record for editing            |
| DELETE | `/api/v1/review/records/{id}/lock`  | Reviewer, Admin        | Release lock                       |
| GET    | `/api/v1/review/{batch_id}/progress`| All                    | Live review progress counts        |
| GET    | `/api/v1/audit/logs`                | Reviewer, Admin        | Audit change logs                  |
| GET    | `/api/v1/audit/logs/export`         | Reviewer, Admin        | Export logs as CSV                 |
| GET    | `/api/v1/audit/dashboard`           | All                    | KPI stats                          |
| GET    | `/api/v1/audit/notifications`       | All                    | User notifications                 |
| POST   | `/api/v1/audit/notifications/read-all` | All               | Mark all notifications read        |
| GET    | `/api/v1/settings/`                 | Admin                  | List all settings                  |
| PATCH  | `/api/v1/settings/{key}`            | Admin                  | Update a setting                   |
| GET    | `/api/v1/settings/rules`            | Admin                  | List all 45 decision rules         |
| PATCH  | `/api/v1/settings/rules/{id}`       | Admin                  | Toggle/configure a rule            |

Full interactive docs: http://localhost:8000/docs

---

## Roles & Permissions

| Feature                     | Uploader | Reviewer | Admin |
|-----------------------------|----------|----------|-------|
| Upload files                | ✅       | ✅       | ✅    |
| View own batches            | ✅       | ✅       | ✅    |
| View all batches            | ❌       | ✅       | ✅    |
| Review records              | ❌       | ✅       | ✅    |
| Apply batch to DB           | ❌       | ✅       | ✅    |
| View audit logs             | ❌       | ✅       | ✅    |
| Manage users                | ❌       | ❌       | ✅    |
| Configure settings          | ❌       | ❌       | ✅    |
| Toggle decision rules       | ❌       | ❌       | ✅    |

---

## Fast Review Flow (1k–2k records)

Designed for minimal clicks:

```
1. GET /review/{batch_id}/next          ← fetches first pending + auto-locks it
2. Reviewer sees incoming vs existing side by side
3. PATCH /review/records/{id}           ← approve / reject / edit+approve
   { "review_status": "approved" }      ← 1 click, no edit
   { "review_status": "approved",
     "edited_data": { "zip": "60601" }} ← inline edit + approve
   { "review_status": "rejected",
     "rejection_reason": "Duplicate" }
4. Repeat from step 1 with after_id=<last_id>
5. When /next returns 404 → all done

Bulk shortcut (whole page of near-identical records):
POST /review/records/bulk
{ "record_ids": [1,2,3,...], "review_status": "approved" }
```

---

## Key Configuration (via Admin settings page)

| Setting Key                  | Default | Description                           |
|------------------------------|---------|---------------------------------------|
| `fuzzy_match_threshold`      | 85      | Minimum rapidfuzz score (0–100)       |
| `ai_confidence_threshold`    | 95      | Min AI confidence for auto-approve    |
| `fuzzy_match_enabled`        | true    | Toggle fuzzy matching                 |
| `ai_match_enabled`           | true    | Toggle AI matching                    |
| `auto_approve_exact`         | true    | Auto-approve 100% exact matches       |
| `batch_chunk_size`           | 5000    | Rows per processing chunk             |
| `ai_model`                   | azure/gpt-4o | LiteLLM model string             |
| `existing_franchisee_table`  | franchisees | Your actual table name            |
| `existing_hq_table`          | hq_addresses | Your actual table name           |
| `existing_contact_table`     | contacts | Your actual table name              |

---

## Running Tests

```bash
pip install pytest pytest-asyncio httpx
pytest tests/ -v
```

---

## Environment Variables Reference

See `.env.example` for the full list with descriptions.

**Minimum required to run:**
```env
DB_SERVER=your-server.database.windows.net
DB_NAME=your_database
DB_USER=your_user
DB_PASSWORD=your_password
SECRET_KEY=your-very-long-random-secret
USE_LOCAL=true
```

**To switch to Azure Blob Storage:**
```env
USE_LOCAL=false
AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=https;...
```

**To use a different AI provider:**
```env
AI_PROVIDER=openai
OPENAI_API_KEY=sk-...
```

<!-- backend docker build -->
docker build -t frandatabit.azurecr.io/backend:<version> .    
docker push frandatabit.azurecr.io/backend:<version>  

<!-- background process docker build -->
docker build -f .\Dockerfile.bgprocess -t frandatabit.azurecr.io/bg_process:<version> .
docker push frandatabit.azurecr.io/bg_process:<version>

<!-- frontend docker build -->
docker build -t frandatabit.azurecr.io/frontend:<version> . 
docker push frandatabit.azurecr.io/frontend:<version> 