# Motion Rehab — Backend API & Biomechanical Analysis Engine

> **Repository:** `motion-rehab-backend` · **Language:** Python 3.12+ · **Framework:** FastAPI · **Scope:** backend only (bachelor's thesis project)

---

## How to read this document (instructions for Kiro CLI)

This `README.md` is **both documentation and the primary build specification**. Kiro CLI MUST read it completely before writing any code, then implement the backend **phase by phase** as defined in [Section 7](#7-step-by-step-implementation-plan-for-kiro-cli-phases-1-to-6).

The key words **MUST**, **MUST NOT**, **SHOULD** and **MAY** are used as in RFC 2119.

Non-negotiable rules:

1. **Backend only.** Do NOT create frontend code, 3D avatar code (Three.js / Mixamo) or browser webcam / MediaPipe capture code. The web client performs rendering and MediaPipe Pose extraction in the browser and sends structured JSON (landmarks + timestamps) to this server.
2. **Phases are sequential.** Do not start Phase *N+1* until every item in the *Definition of Done* of Phase *N* passes (including its `pytest` commands).
3. **Sections 4, 5 and 6 are normative.** Table names, column names, routes, JSON field names, enum values, error codes, constants and formulas defined here MUST be used exactly as written.
4. **No silent invention.** When something is genuinely unspecified, choose the simplest option consistent with this document and record the decision in `docs/DECISIONS.md` (one bullet per decision).
5. **Every endpoint MUST have tests** for the success path and for each documented error path (401, 403, 404, 409, 413, 422 as applicable).
6. **Never** log or persist plaintext passwords, raw tokens, or raw landmark payloads in log output. Never commit `.env`.
7. **Biomechanics code is pure.** `app/services/biomechanics.py` and `app/services/preprocessing.py` MUST NOT import FastAPI, SQLAlchemy, or perform I/O.

---

## Table of Contents

1. [Project Overview & Architecture](#1-project-overview--architecture)
2. [Tech Stack & Dependencies](#2-tech-stack--dependencies)
3. [Directory & Module Structure](#3-directory--module-structure)
4. [Database Schema (ERD & Table Definitions)](#4-database-schema-erd--table-definitions)
5. [Complete API Endpoint Specification](#5-complete-api-endpoint-specification)
6. [Biomechanical Engine Specification](#6-biomechanical-engine-specification)
7. [Step-by-Step Implementation Plan for Kiro CLI (Phases 1 to 6)](#7-step-by-step-implementation-plan-for-kiro-cli-phases-1-to-6)
8. [Setup, Running & Testing Instructions](#8-setup-running--testing-instructions)

---

# 1. Project Overview & Architecture

## 1.1 What Motion Rehab is

**Motion Rehab** is a web-based tele-rehabilitation / physical-therapy platform that bridges in-clinic kinesiotherapy and home recovery. Patients often perform prescribed exercises incorrectly at home (poor adherence, compensatory movements, re-injury risk) and clinicians have no objective visibility between visits. Motion Rehab combines:

1. **A web client (out of scope here)** that shows a 3D avatar demonstrating the exercise at the prescribed cadence while the patient's webcam is processed **locally in the browser** with **MediaPipe Pose** to produce skeletal landmarks.
2. **This Python backend (the only scope of this repository)**: an API, a biomechanical evaluation engine, a persistence layer and a clinical workflow orchestrator. It ingests structured skeletal time series, cleans and analyses movement mathematically, stores longitudinal metrics and powers the doctor ↔ patient feedback loop.

## 1.2 Scope

| In scope (this repository) | Out of scope (do NOT build) |
|---|---|
| Authentication, JWT, RBAC (`patient`, `doctor`, `admin`), doctor↔patient assignments | Any frontend (React/Vue/HTML UI), Three.js, Mixamo `.glb` animations |
| Exercise catalog and personalised rehabilitation plans | Webcam capture, MediaPipe inference, video processing |
| Session lifecycle + motion data ingestion + validation + normalisation | Mobile apps, push notification providers (FCM/APNs), e-mail/SMS |
| Biomechanical analysis engine (NumPy/SciPy) and scoring | Training machine-learning models |
| Persistence, trace storage, longitudinal progress analytics | Cloud infrastructure, CI/CD pipelines, Kubernetes |
| Clinical review/feedback workflow, notifications (REST + WebSocket) | Multi-node WebSocket fan-out (Redis pub/sub) — documented limitation |
| Structured logging and global error handling | Rate limiting / WAF |

## 1.3 Actors and permission summary

| Capability | `patient` | `doctor` (kinesiotherapist) | `admin` |
|---|---|---|---|
| Register / log in / refresh / log out | yes | yes (must be **verified** by admin before clinical actions) | created by seed or by another admin |
| View own profile | yes | yes | yes |
| Manage users, verify doctors, activate/deactivate accounts | no | no | **yes** |
| Create/end doctor↔patient assignments | no | no | **yes** |
| Read exercise catalog | yes | yes | yes |
| Create/update/deactivate exercises | no | yes (**own** exercises only) | yes (all) |
| Create/update plans | no | yes (**assigned patients only**) | yes (all) |
| Read plans | own only | assigned patients only | all |
| Start/ingest/finalize/abort sessions | **own only** | no | no |
| Read sessions, repetitions, deviations, traces | own only | assigned patients only | all |
| Submit clinical feedback / adjust plan targets | no | yes (**assigned patients only**) | no (read-only oversight) |
| Read feedback | own sessions only | assigned patients only | all |
| Read progress analytics | own only | assigned patients only | all |
| Notifications (REST + WebSocket) | own | own | own |
| System overview (`/admin/overview`) | no | no | yes |

## 1.4 Architecture diagram

```text
+------------------------------------+
|  WEB CLIENT  (OUT OF SCOPE)        |
|  - Three.js / Mixamo 3D avatar     |
|  - Webcam + MediaPipe Pose (JS)    |
|  - Patient / Doctor / Admin UIs    |
+-----------------+------------------+
                  | HTTPS REST (JSON, Bearer JWT)            WebSocket
                  | landmarks + timestamps                   /ws/notifications?token=<JWT>
                  v                                                  ^
+------------------------------------------------------------------+ |
| FASTAPI API LAYER   (app/main.py, app/api/v1/*)                   | |
|  Middleware : request-id -> access log -> CORS -> body-size limit  | |
|  Routers    : auth | users | exercises | plans | sessions |        | |
|               progress | feedback | notifications | ws | admin     | |
|  Deps       : get_db, get_current_user, require_roles, scope guards | |
|  Errors     : AppError -> JSON envelope                            | |
|               {error_code, message, details, timestamp, request_id}| |
+---------+--------------------+--------------------+--------------+ |
          |                    |                    |                |
          v                    v                    v                |
+------------------+  +------------------------+  +--------------------------+
| DOMAIN SERVICES  |  | MOTION PIPELINE (pure) |  | NOTIFICATION SERVICE     |
| auth_service     |  | session_service        |  | notification_service     |-----+
| user_service     |  |   -> motion_ingestion  |  | ws_manager (in-process   |     |
| exercise_service |  |   -> preprocessing     |  |   connection registry)   |     |
| plan_service     |  |   -> biomechanics      |  +------------+-------------+     |
| feedback_service |  |      (NumPy / SciPy)   |               |                   |
| progress_service |  +-----------+------------+               |                   |
+--------+---------+              |                            |                   |
         |                        |                            |                   |
         v                        v                            v                   |
+------------------------------------------------------------------------------+   |
| PERSISTENCE                                                                   |   |
|  SQLAlchemy 2.0 (async) + Alembic   | SQLite (dev/test)  | PostgreSQL (prod)  |   |
|  users, assignments, refresh_tokens, exercises, plans, plan_exercises,        |   |
|  exercise_sessions, session_batches, session_repetitions, session_deviations, |   |
|  session_traces, doctor_feedback, notifications                               |   |
|  TraceStore (compressed .npz files on disk; path + checksum stored in DB)     |   |
+------------------------------------------------------------------------------+   |
                                                                                    |
        persisted notification row  --commit-->  push via ws_manager  -------------+
```

## 1.5 Layering rules

| Layer | Package | Rules |
|---|---|---|
| Transport | `app/api/v1/*` | Parse/validate HTTP input, call exactly one service use-case, map result to a response schema. **No business logic. No `commit()`.** |
| Use-cases | `app/services/*_service.py` | Own authorisation checks that need data (assignment checks), orchestrate repositories/engines, **own the transaction (`await db.commit()`)**, emit notifications after commit. |
| Pure engines | `app/services/preprocessing.py`, `app/services/biomechanics.py` | NumPy/SciPy only. Deterministic. No DB, no HTTP, no logging side effects beyond `logging.getLogger(__name__)` debug messages. |
| Persistence | `app/models/*`, `app/db/*` | SQLAlchemy 2.0 typed models (`Mapped[...]`, `mapped_column`). No business rules. |
| Contracts | `app/schemas/*` | Pydantic v2 models. All request validation lives here. |

**Transaction rule:** a service use-case that mutates data calls `await db.commit()` once at its end (or `await db.rollback()` on error). `get_db` only provides the session and rolls back on exception. WebSocket pushes happen **after** a successful commit and MUST NOT be able to fail the request (wrap in `try/except`, log the failure).

## 1.6 Exercise-session lifecycle (state machine)

```text
 POST /sessions/start
         |
         v
  +--------------+    POST /sessions/{id}/batches (0..n times)
  | in_progress  |<------------------------------------------+
  +---+------+---+------------------------------------------+
      |      |
      |      +-- POST /sessions/{id}/abort  or idle timeout --> +---------+
      |                                                         | aborted |
      | POST /sessions/{id}/finalize                            +---------+
      v
  +------------+   analysis OK                 +-----------+
  | finalizing |------------------------------>| completed |  (review_status = pending)
  +-----+------+                               +-----------+
        |  insufficient data / analysis error  +--------+
        +------------------------------------->| failed |
                                               +--------+
```

| From | To | Trigger | Notes |
|---|---|---|---|
| — | `in_progress` | `POST /sessions/start` | one `in_progress` session per patient at a time |
| `in_progress` | `in_progress` | `POST /sessions/{id}/batches` | updates counters |
| `in_progress` | `finalizing` | `POST /sessions/{id}/finalize` | compare-and-set `UPDATE … WHERE status='in_progress'`; rowcount 0 ⇒ 409 |
| `finalizing` | `completed` | analysis succeeded | `analysis_status='succeeded'`, `review_status='pending'` |
| `finalizing` | `failed` | `INSUFFICIENT_DATA_QUALITY` or unexpected analysis error | `analysis_status='failed'`, `analysis_error` set |
| `in_progress` | `aborted` | `POST /sessions/{id}/abort` or idle timeout (`SESSION_IDLE_TIMEOUT_MINUTES`) | stale sessions are swept lazily on `POST /sessions/start` |
| `finalizing` older than 5 min | `failed` | lazy sweep | crash recovery |

Every other transition MUST raise `409 INVALID_SESSION_STATE`.

## 1.7 Global conventions

| Topic | Convention |
|---|---|
| Base path | All REST routes live under `/api/v1`. Exceptions: `GET /health`, `GET /health/ready` and WebSocket `/ws/notifications`. |
| IDs | UUID v4 primary keys (`sqlalchemy.Uuid(as_uuid=True)`), serialised as lowercase strings. |
| Time | All timestamps are timezone-aware **UTC**, ISO 8601 (`2026-01-31T09:15:00Z`). Use a `UTCDateTime` `TypeDecorator` so SQLite returns aware datetimes. Dates (`start_date`, `end_date`) are `YYYY-MM-DD`. |
| Motion time | Motion timestamps are **milliseconds** (`timestamp_ms`, float allowed). Stored/analysed time is relative to the first accepted frame (`t_ms`, starts at 0). |
| Angles | Degrees, `float`. Angular velocity in degrees/second. |
| JSON | `snake_case` field names. Enum values are lowercase strings exactly as listed in this document. |
| Pagination | `limit` (1–100, default 20) and `offset` (≥0, default 0). Responses use `Page[T] = {items, total, limit, offset}`. |
| Authentication | `Authorization: Bearer <access_token>`. |
| Errors | Always the JSON envelope in §5.0.1. FastAPI's default `{"detail": ...}` body MUST never reach clients. |
| Object-level authorisation | Role mismatch ⇒ `403 FORBIDDEN`. Valid role but the object is outside the caller's scope (not own, not assigned) ⇒ **`404 NOT_FOUND`** (no existence leak). This applies to path params, query params and body references alike. |
| Soft delete | Clinical records are never hard-deleted through the API. Exercises/users are deactivated (`is_active=false`). |
| Email | Normalised to lowercase + stripped before storing/lookup. |
| Passwords | 8–72 bytes (UTF-8), at least one letter and one digit. Hashed with bcrypt via passlib. |
| Idempotency | Motion batches are idempotent per `(session_id, batch_seq)` (see §5.4). |

## 1.8 Glossary

| Term | Meaning |
|---|---|
| **Landmark** | One MediaPipe Pose point: `x, y, z, visibility`. 33 named points (see §6.1). |
| **Primary angle** | The joint angle defined by a landmark triplet (proximal, vertex, distal) that the exercise is judged on. |
| **Peak (target extreme)** | The extreme of the primary angle a repetition aims for: a **maximum** when `peak_direction='increase'`, a **minimum** when `'decrease'`. |
| **ROM** | Range of motion: max − min (peak-to-peak) of an angle series. |
| **Rep** | One movement cycle: onset → peak → offset. |
| **Set** | A group of consecutive reps separated from the next group by a rest gap ≥ `SET_GAP_MS`. |
| **Deviation** | A timestamped posture/form problem (compensation, insufficient ROM, cadence). |
| **Effective targets** | Exercise defaults merged with the plan's per-patient overrides, snapshotted into the session at start. |
| **Trace** | Normalised landmarks + analytical series (angles, velocities, metrics) of a session, stored as a compressed `.npz`. |

---

# 2. Tech Stack & Dependencies

## 2.1 Stack decisions (fixed)

| Concern | Decision |
|---|---|
| Language | Python **3.12+** |
| Web | **FastAPI** + **Uvicorn** (async), WebSockets for notifications |
| Validation/Settings | **Pydantic v2** + **pydantic-settings** (`.env`) |
| ORM | **SQLAlchemy 2.0 async** (`AsyncSession`), **Alembic** (async template, `render_as_batch=True` for SQLite) |
| Databases | SQLite via `aiosqlite` (dev/test); PostgreSQL via `asyncpg` (production-ready URL) |
| Auth | **PyJWT** (HS256) + **passlib[bcrypt]**; refresh-token rotation stored hashed in DB |
| Signal processing | **NumPy** + **SciPy** (`scipy.signal.savgol_filter`, `butter`/`sosfiltfilt`, `find_peaks`) |
| Logging | **structlog** (JSON in production, console in development), correlation via `X-Request-ID` |
| Testing | **pytest**, **pytest-asyncio** (`asyncio_mode = auto`), **httpx** (`AsyncClient` + `ASGITransport`), Starlette `TestClient` for WebSocket tests |

> **Why PyJWT instead of python-jose:** python-jose is poorly maintained; PyJWT is actively maintained and sufficient for HS256.
> **bcrypt pin:** `passlib 1.7.4` is incompatible with `bcrypt >= 4.1`; therefore `bcrypt==4.0.1` MUST be pinned.

## 2.2 `requirements.txt` (runtime — exact content)

```text
fastapi>=0.115,<1.0
uvicorn[standard]>=0.30,<1.0
pydantic>=2.8,<3.0
pydantic-settings>=2.4,<3.0
email-validator>=2.1,<3.0
SQLAlchemy>=2.0.35,<2.1
aiosqlite>=0.20,<1.0
asyncpg>=0.29,<1.0
alembic>=1.13,<2.0
PyJWT>=2.9,<3.0
passlib[bcrypt]==1.7.4
bcrypt==4.0.1
python-multipart>=0.0.9
numpy>=1.26,<3.0
scipy>=1.13,<2.0
structlog>=24.1
```

## 2.3 `requirements-dev.txt` (exact content)

```text
-r requirements.txt
pytest>=8.2
pytest-asyncio>=0.23
pytest-cov>=5.0
httpx>=0.27
ruff>=0.5
```

## 2.4 Configuration (`app/core/config.py`, `pydantic-settings`, loaded from `.env`)

`Settings` MUST be a `BaseSettings` subclass exposed through a cached `get_settings()` function. All names are upper-case environment variables.

| Variable | Default | Description |
|---|---|---|
| `APP_NAME` | `Motion Rehab API` | OpenAPI title |
| `ENVIRONMENT` | `development` | `development` \| `test` \| `production` |
| `DEBUG` | `false` | Enables verbose error `details` in non-production only |
| `API_V1_PREFIX` | `/api/v1` | Router prefix |
| `DATABASE_URL` | `sqlite+aiosqlite:///./motion_rehab.db` | PostgreSQL: `postgresql+asyncpg://user:pass@localhost:5432/motion_rehab` |
| `SECRET_KEY` | *(required, no default)* | ≥ 32 chars; app MUST refuse to start in `production` with a weak/default key |
| `JWT_ALGORITHM` | `HS256` | |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `30` | |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | |
| `BCRYPT_ROUNDS` | `12` | bcrypt cost factor (tests use `4`) |
| `CORS_ORIGINS` | `["http://localhost:3000","http://localhost:5173"]` | JSON list |
| `FIRST_ADMIN_EMAIL` | `admin@example.com` | Used by `scripts/seed.py` |
| `FIRST_ADMIN_PASSWORD` | `ChangeMe123` | Used by `scripts/seed.py` (dev only) |
| `LOG_LEVEL` | `INFO` | |
| `LOG_FORMAT` | `console` | `console` \| `json` |
| `TRACE_STORAGE_DIR` | `./data/traces` | Root for `.npz` trace artefacts |
| `PURGE_RAW_BATCHES_AFTER_ANALYSIS` | `false` | If `true`, delete `session_batches.payload_gz` after a successful analysis |
| `MAX_BODY_BYTES` | `5000000` | Request body limit (413 beyond) |
| `MAX_FRAMES_PER_BATCH` | `600` | |
| `MAX_FRAMES_PER_SESSION` | `60000` | ≈ 33 min at 30 FPS |
| `SESSION_IDLE_TIMEOUT_MINUTES` | `30` | |
| `MIN_LANDMARK_VISIBILITY` | `0.5` | Below ⇒ landmark masked |
| `MAX_GAP_MS` | `300` | Max gap that is interpolated; larger gaps stay masked |
| `MIN_EFFECTIVE_FPS` | `10` | Below ⇒ `INSUFFICIENT_DATA_QUALITY` |
| `MIN_USABLE_FRAMES` | `30` | Resampled samples with all required landmarks valid |
| `QUALITY_WARNING_RATIO` | `0.4` | Low-confidence ratio above ⇒ warning |
| `MAX_LOW_CONFIDENCE_RATIO` | `0.6` | Above ⇒ `INSUFFICIENT_DATA_QUALITY` |
| `BATCH_MAX_DROP_RATIO` | `0.2` | Batch with a larger share of dropped frames ⇒ 422 |
| `TARGET_FS_HZ` | `30` | Uniform analysis sampling rate |
| `FILTER_METHOD` | `savgol` | `savgol` \| `butterworth` \| `none` |
| `SG_WINDOW_SAMPLES` | `9` | Odd |
| `SG_POLYORDER` | `3` | |
| `BUTTER_ORDER` | `2` | |
| `BUTTER_CUTOFF_HZ` | `6.0` | |
| `MIN_PEAK_DISTANCE_MS` | `500` | Minimum spacing of detected reps |
| `SET_GAP_MS` | `4000` | Rest gap that starts a new set |
| `REP_ONSET_FRACTION` | `0.10` | Onset/offset threshold as fraction of rep excursion |
| `DEVIATION_MERGE_GAP_MS` | `200` | Merge deviation runs closer than this |
| `WS_HEARTBEAT_SECONDS` | `25` | |

---
# 3. Directory & Module Structure

## 3.1 Folder tree

```text
motion-rehab-backend/
├── README.md                         # this specification
├── .env.example                      # documented environment template (never commit .env)
├── .gitignore
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
├── alembic.ini
├── ruff.toml                         # linter config (line-length = 100)
├── docs/
│   └── DECISIONS.md                  # decisions taken where the spec was silent
├── alembic/
│   ├── env.py                        # async Alembic env, render_as_batch=True
│   ├── script.py.mako
│   └── versions/                     # 0001_phase1 … 0006_phase6 (one migration per phase)
├── app/
│   ├── __init__.py
│   ├── main.py                       # app factory, lifespan, middleware, routers, handlers
│   ├── core/
│   │   ├── config.py                 # Settings + get_settings()
│   │   ├── security.py               # bcrypt hashing, JWT encode/decode, refresh token hashing
│   │   ├── errors.py                 # AppError hierarchy, error codes, exception handlers
│   │   ├── logging.py                # structlog configuration, log helpers
│   │   └── middleware.py             # RequestIdMiddleware, AccessLogMiddleware, BodySizeLimitMiddleware
│   ├── db/
│   │   ├── base.py                   # DeclarativeBase, naming convention, UTCDateTime, JSONType
│   │   ├── session.py                # async engine, sessionmaker, get_db, SQLite PRAGMA foreign_keys=ON
│   │   └── seed.py                   # idempotent seeding functions (admin, exercises, demo data)
│   ├── models/
│   │   ├── __init__.py               # imports all models (Alembic autogenerate)
│   │   ├── enums.py                  # all string enums (see §1.8 / §4)
│   │   ├── user.py                   # User, DoctorPatientAssignment, RefreshToken
│   │   ├── exercise.py               # Exercise
│   │   ├── plan.py                   # RehabilitationPlan, PlanExercise
│   │   ├── session.py                # ExerciseSession, SessionBatch, SessionTrace
│   │   ├── analysis.py               # SessionRepetition, SessionDeviation
│   │   ├── feedback.py               # DoctorFeedback
│   │   └── notification.py           # Notification
│   ├── schemas/
│   │   ├── common.py                 # Page[T], ErrorEnvelope, shared types
│   │   ├── auth.py                   # Register/Login/Token/Refresh schemas
│   │   ├── user.py                   # UserRead, UserCreate(Admin), UserUpdate, Assignment schemas
│   │   ├── exercise.py               # Exercise*, PrimaryAngle, CompensationRule
│   │   ├── plan.py                   # Plan*, PlanExercise*, EffectiveTargets schema
│   │   ├── motion.py                 # SessionStart, Landmark, Frame, MotionBatch, BatchAck
│   │   ├── session.py                # SessionRead, SessionAnalysisRead, Repetition/Deviation read, TraceRead
│   │   ├── analytics.py              # ProgressReport and nested trend schemas, AdminOverview
│   │   ├── feedback.py               # FeedbackCreate/Read, PlanAdjustment
│   │   └── notification.py          # NotificationRead, WS message schemas
│   ├── api/
│   │   ├── deps.py                   # get_db, get_current_user, require_roles, pagination params
│   │   └── v1/
│   │       ├── router.py             # aggregates all v1 routers
│   │       ├── auth.py               # /auth/*
│   │       ├── users.py              # /users/*, /assignments/*, /doctors/me/*, /patients/me/doctors
│   │       ├── exercises.py          # /exercises/*
│   │       ├── plans.py              # /plans/*, /patients/me/plans*, /patients/me/targets
│   │       ├── sessions.py           # /sessions/* (start, batches, finalize, abort, reads, trace)
│   │       ├── progress.py           # /patients/{id}/progress, /patients/me/progress
│   │       ├── feedback.py           # /sessions/{id}/feedback, /doctors/me/review-queue
│   │       ├── notifications.py      # /notifications/*
│   │       ├── admin.py              # /admin/overview
│   │       └── health.py             # /health, /health/ready (mounted at root)
│   ├── ws/
│   │   └── notifications.py          # WebSocket route /ws/notifications
│   ├── services/
│   │   ├── auth_service.py           # register, login, refresh rotation, logout, change password
│   │   ├── user_service.py           # user admin ops, assignments, scope helpers (is_assigned)
│   │   ├── exercise_service.py       # exercise CRUD, required_landmarks derivation
│   │   ├── plan_service.py           # plan CRUD, effective-target resolution, plan versioning
│   │   ├── session_service.py        # start/abort/finalize orchestration, state machine, sweeper
│   │   ├── motion_ingestion.py       # batch validation, ordering/dup/gap policy, batch persistence
│   │   ├── preprocessing.py          # PURE: assemble, mask, resample, normalise, quality report
│   │   ├── biomechanics.py           # PURE: filtering, angles, segmentation, deviations, scoring
│   │   ├── trace_store.py            # TraceStore protocol + LocalFileTraceStore (.npz)
│   │   ├── progress_service.py       # longitudinal aggregation (Python-side grouping)
│   │   ├── feedback_service.py       # feedback + plan adjustments + review status
│   │   ├── notification_service.py   # create/persist notifications, mark read, dispatch after commit
│   │   └── ws_manager.py             # in-process registry user_id -> set[WebSocket], heartbeat
│   └── utils/
│       ├── landmarks.py              # 33 MediaPipe names/indices, mirror(), RULE_LANDMARKS
│       ├── time.py                   # utcnow(), week_start(), date helpers
│       └── synthetic.py              # deterministic synthetic motion generator (tests + scripts)
├── scripts/
│   ├── __init__.py
│   ├── seed.py                       # python -m scripts.seed [--demo]
│   ├── simulate_session.py           # end-to-end HTTP simulation of a patient session
│   └── sweep_sessions.py             # optional: abort stale sessions
├── data/
│   └── traces/                       # runtime trace artefacts (git-ignored)
└── tests/
    ├── conftest.py                   # engine/session fixtures, app client, auth helpers, factories
    ├── factories.py                  # create_user(), create_exercise(), create_plan(), create_session()
    ├── phase1/  phase2/  phase3/  phase4/  phase5/  phase6/
    └── test_migrations.py            # alembic upgrade head == models metadata
```

## 3.2 Responsibility of every module

| File | Responsibility |
|---|---|
| `app/main.py` | `create_app()` factory: configure logging, register middleware (order: body-size limit → request-id → access log → CORS), include `api/v1/router.py` under `API_V1_PREFIX`, include `health` and `ws` routers at root, register exception handlers, lifespan creates `TRACE_STORAGE_DIR`. Exposes module-level `app = create_app()`. |
| `core/config.py` | Typed settings (§2.4); validation of `SECRET_KEY` strength in production. |
| `core/security.py` | `hash_password`, `verify_password`, `create_access_token`, `create_refresh_token`, `decode_token` (raises `AppError` subclasses `TokenExpiredError`/`InvalidTokenError`), `hash_refresh_token` (SHA-256 hex). JWT claims: `sub`, `role`, `type` (`access`/`refresh`), `jti`, `iat`, `exp`. |
| `core/errors.py` | `AppError(status_code, error_code, message, details)` plus subclasses (`NotFoundError`, `ForbiddenError`, `ConflictError`, `UnauthorizedError`, `ValidationAppError`, `PayloadTooLargeError`, …); handlers for `AppError`, `RequestValidationError`, `StarletteHTTPException`, `Exception` all producing the envelope of §5.0.1. |
| `core/logging.py` | `configure_logging(settings)`, `get_logger(name)`; contextvars binding of `request_id`, `user_id`, `role`. |
| `core/middleware.py` | `RequestIdMiddleware` (accept/validate/generate `X-Request-ID`, echo in response), `AccessLogMiddleware` (one `http.request` log per request), `BodySizeLimitMiddleware` (413 via `Content-Length` and streamed counting). |
| `db/base.py` | `Base`, constraint naming convention, `UTCDateTime`, `JSONType` (`JSON().with_variant(JSONB, "postgresql")`), mixins (`TimestampMixin`, `UUIDPKMixin`). |
| `db/session.py` | `create_async_engine`, `async_sessionmaker(expire_on_commit=False)`, `get_db` dependency, SQLite `PRAGMA foreign_keys=ON` connect listener. |
| `db/seed.py` | `seed_admin`, `seed_exercises`, `seed_demo` — all **idempotent** (upsert by unique key). |
| `models/*` | Table definitions exactly as §4. |
| `schemas/*` | Pydantic v2 request/response models exactly as §5.0. |
| `api/deps.py` | `get_db`, `get_current_user` (decodes JWT, loads user, rejects inactive), `require_roles(*roles)`, `require_verified_doctor`, `PaginationParams`. |
| `api/v1/*.py` | Thin routers (see §3.1 comments). |
| `ws/notifications.py` | WebSocket endpoint: authenticate via `token` query param, register in `ws_manager`, send `hello`, heartbeat, handle client `ack`/`pong`, unregister on disconnect. |
| `services/auth_service.py` | Registration (doctor ⇒ `is_verified=false`), login (updates `last_login_at`), refresh rotation with reuse detection, logout, password change. |
| `services/user_service.py` | Admin user management, doctor verification, assignment create/end, helper `assert_doctor_patient_access(db, doctor_id, patient_id)` and `list_assigned_patient_ids(db, doctor_id)`. |
| `services/exercise_service.py` | CRUD, derives and stores `required_landmarks` (§6.1.3), ownership checks. |
| `services/plan_service.py` | Plan CRUD, plan-exercise operations, `resolve_effective_targets(plan_exercise, exercise)`, `version` bump on every change. |
| `services/session_service.py` | `start_session`, `abort_session`, `finalize_session` (calls ingestion → preprocessing → biomechanics in a worker thread via `run_in_threadpool`), persists results, triggers notifications. |
| `services/motion_ingestion.py` | `ingest_batch(db, session, batch)`: structural + required-joint validation, ordering/duplicate policy, `batch_seq` idempotency, gzip persistence, counters update. |
| `services/preprocessing.py` | **Pure.** `preprocess(frames, meta, required_landmarks, cfg) -> PreparedSeries` (§6.2). |
| `services/biomechanics.py` | **Pure.** `analyze(series, targets, cfg) -> AnalysisResult` (§6.3–6.9) and all sub-functions listed in §6.10. |
| `services/trace_store.py` | `TraceStore` protocol (`save/load/delete`) + `LocalFileTraceStore`. |
| `services/progress_service.py` | `build_progress_report(...)` (§5.5). |
| `services/feedback_service.py` | `submit_feedback` (validates scope, applies plan adjustments atomically, updates `review_status`, notifies patient). |
| `services/notification_service.py` | `notify(db, user_id, type, severity, title, body, data) -> Notification` (adds row, no commit) and `dispatch(notifications)` (post-commit WS push). |
| `services/ws_manager.py` | `ConnectionManager` with `connect/disconnect/send_to_user`; failures drop the dead socket. |
| `utils/landmarks.py` | `LANDMARK_NAMES` (index→name), `LANDMARK_INDEX`, `mirror(name)`, `mirror_triplet`, `RULE_LANDMARKS`. |
| `utils/synthetic.py` | Deterministic generator of synthetic MediaPipe frames with known ground-truth angles (§7, Phase 3/4 tests). |
| `scripts/seed.py` | CLI wrapper around `db/seed.py`. |
| `scripts/simulate_session.py` | Logs in as a patient and replays a synthetic session through the real HTTP API. |
| `tests/conftest.py` | In-memory SQLite with `StaticPool`, schema via `Base.metadata.create_all`, `httpx.AsyncClient(transport=ASGITransport(app))`, helpers `auth_headers(user)`. |

---

# 4. Database Schema (ERD & Table Definitions)

## 4.1 Conventions

- All PKs are `UUID` (`id`). All tables have `created_at` (and `updated_at` where mutable), both `UTCDateTime`, defaults set in Python (`utcnow`) **and** `server_default=func.now()`.
- Enums are stored as `VARCHAR` with a `CHECK` constraint (`sqlalchemy.Enum(..., native_enum=False, create_constraint=True)`), never as native PostgreSQL enums (simplifies migrations).
- JSON columns use `JSONType` (JSON on SQLite, JSONB on PostgreSQL).
- Foreign keys: `ON DELETE RESTRICT` unless stated; child rows of a session use `ON DELETE CASCADE`.
- SQLite `PRAGMA foreign_keys=ON` MUST be enabled on every connection.

## 4.2 Enumerations (`app/models/enums.py`)

| Enum | Values |
|---|---|
| `UserRole` | `patient`, `doctor`, `admin` |
| `PlanStatus` | `active`, `paused`, `completed` |
| `SessionStatus` | `in_progress`, `finalizing`, `completed`, `failed`, `aborted` |
| `ReviewStatus` | `not_applicable`, `pending`, `reviewed` |
| `AnalysisStatus` | `not_run`, `succeeded`, `failed` |
| `CoordinateSpace` | `2D`, `3D` |
| `LandmarkSource` | `image_normalized`, `world_meters` |
| `Laterality` | `left`, `right`, `bilateral` |
| `PeakDirection` | `increase`, `decrease` |
| `CameraView` | `frontal`, `sagittal`, `any` |
| `BodyRegion` | `shoulder`, `elbow`, `wrist`, `hip`, `knee`, `ankle`, `spine`, `full_body` |
| `Severity` | `low`, `medium`, `high` |
| `DeviationType` | `trunk_lateral_lean`, `trunk_forward_lean`, `hip_drop`, `shoulder_hike`, `knee_valgus`, `bilateral_asymmetry`, `insufficient_rom`, `rom_exceeded`, `rushed_cadence`, `slow_cadence` |
| `RepInvalidReason` | `ROM_INSUFFICIENT`, `ROM_EXCEEDED`, `TOO_FAST`, `TOO_SLOW`, `COMPENSATION_HIGH`, `TRACKING_LOSS`, `INCOMPLETE_REP` |
| `EffortAssessment` | `too_low`, `appropriate`, `too_high` |
| `NotificationType` | `session_completed`, `feedback_received`, `plan_created`, `plan_updated`, `assignment_created`, `doctor_verified` |
| `NotificationSeverity` | `info`, `warning`, `critical` |

`COMPENSATION_TYPES = {trunk_lateral_lean, trunk_forward_lean, hip_drop, shoulder_hike, knee_valgus, bilateral_asymmetry}` (time-series deviations; the rest are rep-level).

## 4.3 Entity-relationship diagram

```text
                          +-----------------------+
                          |        users          |
                          +-----------------------+
                             | 1        | 1       | 1
         (doctor_id)         |          |         |
   +-------------------------+          |         +-------------------------+
   |                                    |                                   |
   v *                                  v *                                 v *
+-----------------------------+   +---------------+                 +----------------+
| doctor_patient_assignments  |   | refresh_tokens|                 | notifications  |
|  doctor_id -> users         |   | user_id       |                 | user_id        |
|  patient_id -> users        |   +---------------+                 +----------------+
+-----------------------------+

users(doctor) 1 ---< rehabilitation_plans >--- 1 users(patient)
rehabilitation_plans 1 ---< plan_exercises >--- 1 exercises
exercises >--- 1 users (created_by)

users(patient) 1 ---< exercise_sessions >--- 1 rehabilitation_plans
exercise_sessions >--- 1 exercises
exercise_sessions >--- 1 plan_exercises
exercise_sessions 1 ---< session_batches        (raw validated frames, gzip JSON)
exercise_sessions 1 ---< session_repetitions    (per-rep metrics)
exercise_sessions 1 ---< session_deviations     (timestamped markers)
exercise_sessions 1 --- 1 session_traces        (pointer to .npz artefact)
exercise_sessions 1 ---< doctor_feedback >--- 1 users(doctor)
```

## 4.4 Table definitions

### 4.4.1 `users`

| Column | Type | Null | Constraints / notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `email` | VARCHAR(255) | no | **UNIQUE**, lowercase |
| `full_name` | VARCHAR(120) | no | |
| `hashed_password` | VARCHAR(255) | no | bcrypt |
| `role` | VARCHAR(16) | no | `UserRole` |
| `is_active` | BOOLEAN | no | default `true` |
| `is_verified` | BOOLEAN | no | default `false` for `doctor`, `true` for `patient`/`admin` |
| `license_number` | VARCHAR(64) | yes | required for `doctor` at registration |
| `last_login_at` | UTCDateTime | yes | |
| `created_at`, `updated_at` | UTCDateTime | no | |

Indexes: `uq_users_email`, `ix_users_role`, `ix_users_is_active`.

### 4.4.2 `doctor_patient_assignments`

| Column | Type | Null | Constraints / notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `doctor_id` | UUID | no | FK → `users.id` (role must be `doctor`, enforced in service) |
| `patient_id` | UUID | no | FK → `users.id` (role must be `patient`, enforced in service) |
| `assigned_by` | UUID | no | FK → `users.id` (admin) |
| `is_active` | BOOLEAN | no | default `true` |
| `ended_at` | UTCDateTime | yes | set when ended |
| `created_at` | UTCDateTime | no | |

Constraints: `UNIQUE(doctor_id, patient_id)` (re-activating an ended assignment flips `is_active=true`, clears `ended_at`). Indexes: `ix_assign_doctor_active(doctor_id, is_active)`, `ix_assign_patient_active(patient_id, is_active)`.
A patient MAY have several doctors; a doctor has many patients. **"Assigned" always means `is_active = true`.**

### 4.4.3 `refresh_tokens`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `user_id` | UUID | no | FK → `users.id` ON DELETE CASCADE |
| `jti` | VARCHAR(36) | no | **UNIQUE** |
| `token_hash` | CHAR(64) | no | **UNIQUE**, SHA-256 hex of the token |
| `expires_at` | UTCDateTime | no | |
| `revoked_at` | UTCDateTime | yes | |
| `replaced_by_jti` | VARCHAR(36) | yes | rotation chain |
| `created_at` | UTCDateTime | no | |

Index: `ix_refresh_user(user_id)`.

### 4.4.4 `exercises`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `code` | VARCHAR(64) | no | **UNIQUE** slug, `^[a-z0-9_]{3,64}$` |
| `name` | VARCHAR(160) | no | |
| `description` | TEXT | no | |
| `body_region` | VARCHAR(16) | no | `BodyRegion` |
| `target_joints` | JSON | no | list of strings, e.g. `["shoulder"]` |
| `laterality` | VARCHAR(12) | no | `Laterality` |
| `recommended_camera_view` | VARCHAR(10) | no | `CameraView`, default `any` |
| `primary_angle` | JSON | no | `{"name": str, "landmarks": [A, B, C], "requires_3d": bool}`; names are **left-side** landmarks; vertex = B |
| `secondary_angles` | JSON | no | list of `{"name", "landmarks": [A,B,C]}` (default `[]`) |
| `peak_direction` | VARCHAR(10) | no | `PeakDirection` |
| `min_angle` | FLOAT | no | 0 ≤ min < max ≤ 180 |
| `max_angle` | FLOAT | no | |
| `tolerance` | FLOAT | no | > 0 and ≤ (max−min)/2 |
| `target_sets` | INTEGER | no | 1–20 |
| `target_reps` | INTEGER | no | 1–100 |
| `target_rep_duration_ms` | INTEGER | no | nominal cadence (drives client avatar pacing) |
| `min_rep_duration_ms` | INTEGER | no | `min ≤ target ≤ max` |
| `max_rep_duration_ms` | INTEGER | no | |
| `allow_overshoot` | BOOLEAN | no | default `true` |
| `min_visibility` | FLOAT | yes | overrides `MIN_LANDMARK_VISIBILITY` |
| `compensation_rules` | JSON | no | list of `CompensationRule` (default `[]`) |
| `required_landmarks` | JSON | no | **server-derived** list (§6.1.3) |
| `is_active` | BOOLEAN | no | default `true` |
| `created_by` | UUID | no | FK → `users.id` |
| `created_at`, `updated_at` | UTCDateTime | no | |

Indexes: `uq_exercises_code`, `ix_exercises_body_region`, `ix_exercises_active(is_active)`.

### 4.4.5 `rehabilitation_plans`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `patient_id` | UUID | no | FK → `users.id` |
| `doctor_id` | UUID | no | FK → `users.id` (author) |
| `title` | VARCHAR(200) | no | |
| `clinical_notes` | TEXT | yes | ≤ 5000 chars |
| `start_date` | DATE | no | |
| `end_date` | DATE | yes | `≥ start_date` |
| `schedule` | JSON | no | `{"days_of_week": ["MON","WED","FRI"]}` (≥ 1 day) |
| `status` | VARCHAR(12) | no | `PlanStatus`, default `active` |
| `version` | INTEGER | no | default 1, +1 on every change to the plan or its exercises |
| `created_at`, `updated_at` | UTCDateTime | no | |

Indexes: `ix_plans_patient_status(patient_id, status)`, `ix_plans_doctor(doctor_id)`.

### 4.4.6 `plan_exercises`

All override columns are **nullable**; `NULL` ⇒ inherit from the exercise.

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `plan_id` | UUID | no | FK → `rehabilitation_plans.id` ON DELETE CASCADE |
| `exercise_id` | UUID | no | FK → `exercises.id` |
| `order_index` | INTEGER | no | ≥ 0 |
| `target_sets`, `target_reps` | INTEGER | yes | overrides |
| `min_angle`, `max_angle`, `tolerance` | FLOAT | yes | overrides (merged result MUST satisfy exercise validation rules) |
| `target_rep_duration_ms`, `min_rep_duration_ms`, `max_rep_duration_ms` | INTEGER | yes | overrides |
| `allow_overshoot` | BOOLEAN | yes | override |
| `compensation_overrides` | JSON | yes | list of `CompensationRule`; replaces the exercise rule with the same `code`, adds new codes |
| `notes` | TEXT | yes | |
| `created_at`, `updated_at` | UTCDateTime | no | |

Constraints: `UNIQUE(plan_id, exercise_id)`, `UNIQUE(plan_id, order_index)`.

### 4.4.7 `exercise_sessions`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK (= `session_id`) |
| `patient_id` | UUID | no | FK → `users.id` |
| `plan_id` | UUID | no | FK → `rehabilitation_plans.id` |
| `exercise_id` | UUID | no | FK → `exercises.id` |
| `plan_exercise_id` | UUID | no | FK → `plan_exercises.id` |
| `status` | VARCHAR(12) | no | `SessionStatus` |
| `review_status` | VARCHAR(14) | no | `ReviewStatus`, default `not_applicable` |
| `analysis_status` | VARCHAR(10) | no | `AnalysisStatus`, default `not_run` |
| `analysis_version` | VARCHAR(16) | yes | e.g. `1.0.0` |
| `analysis_error` | TEXT | yes | |
| `coordinate_space` | VARCHAR(2) | no | `2D`/`3D` |
| `landmark_source` | VARCHAR(20) | no | `LandmarkSource` |
| `video_width_px`, `video_height_px` | INTEGER | yes | required when `landmark_source='image_normalized'` |
| `device_fps` | FLOAT | no | declared sampling rate |
| `client_info` | JSON | yes | free-form (browser, device) ≤ 2 KB |
| `targets_snapshot` | JSON | no | effective targets at start (§6.3) |
| `started_at` | UTCDateTime | no | |
| `last_batch_at` | UTCDateTime | yes | |
| `finalized_at` | UTCDateTime | yes | |
| `reviewed_at` | UTCDateTime | yes | |
| `frames_received` | INTEGER | no | accepted frames, default 0 |
| `last_batch_seq` | INTEGER | no | default −1 |
| `first_timestamp_ms`, `last_timestamp_ms` | FLOAT | yes | raw client clock |
| `duration_ms` | INTEGER | yes | after preprocessing |
| `effective_fps` | FLOAT | yes | |
| `quality` | JSON | yes | `QualityReport` (§6.2) |
| `total_reps`, `valid_reps`, `invalid_reps`, `expected_reps` | INTEGER | yes | `expected_reps = sets × reps` |
| `completion_ratio`, `valid_rep_ratio` | FLOAT | yes | 0–1 |
| `rom_min_deg`, `rom_max_deg`, `rom_p2p_deg` | FLOAT | yes | session-level ROM of primary signal |
| `mean_peak_angle_deg`, `mean_rep_rom_deg`, `target_rom_deg` | FLOAT | yes | |
| `mean_rep_duration_ms`, `mean_peak_angular_velocity_deg_s` | FLOAT | yes | |
| `symmetry_index` | FLOAT | yes | 0–100 (100 = perfect), `NULL` for unilateral |
| `score_overall`, `score_valid_reps`, `score_rom`, `score_symmetry`, `posture_penalty` | FLOAT | yes | §6.8 |
| `score_band` | VARCHAR(10) | yes | `excellent`/`good`/`fair`/`poor` |
| `deviation_count_low`, `deviation_count_medium`, `deviation_count_high` | INTEGER | no | default 0 |
| `has_high_severity` | BOOLEAN | no | default `false` |
| `patient_pain_level`, `patient_exertion` | INTEGER | yes | 0–10, reported at finalize |
| `patient_notes` | TEXT | yes | ≤ 1000 chars |
| `created_at`, `updated_at` | UTCDateTime | no | |

Indexes: `ix_sessions_patient_status(patient_id, status)`, `ix_sessions_patient_finalized(patient_id, finalized_at)`, `ix_sessions_plan(plan_id)`, `ix_sessions_exercise(exercise_id)`, `ix_sessions_review(review_status, finalized_at)`, `ix_sessions_high(has_high_severity)`.

### 4.4.8 `session_batches`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `session_id` | UUID | no | FK → `exercise_sessions.id` ON DELETE CASCADE |
| `batch_seq` | INTEGER | no | ≥ 0 |
| `frame_count` | INTEGER | no | accepted frames in this batch |
| `first_timestamp_ms`, `last_timestamp_ms` | FLOAT | no | |
| `content_sha256` | CHAR(64) | no | hash of the canonical request payload (idempotency) |
| `payload_gz` | LARGEBINARY | yes | gzip(JSON) of accepted frames in canonical named form; `NULL` after purge |
| `created_at` | UTCDateTime | no | |

Constraint: `UNIQUE(session_id, batch_seq)`.

### 4.4.9 `session_repetitions`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `session_id` | UUID | no | FK ON DELETE CASCADE |
| `rep_index` | INTEGER | no | 1-based, global within session |
| `set_index` | INTEGER | no | 1-based |
| `start_ms`, `peak_ms`, `end_ms` | INTEGER | no | relative to session `t_ms` |
| `duration_ms` | INTEGER | no | `end − start` |
| `start_angle_deg`, `peak_angle_deg`, `end_angle_deg` | FLOAT | no | primary angle |
| `rom_deg` | FLOAT | no | peak-to-peak inside the rep |
| `peak_error_deg` | FLOAT | no | signed; positive = beyond target in movement direction (§6.7) |
| `max_angular_velocity_deg_s`, `mean_angular_velocity_deg_s` | FLOAT | no | absolute values |
| `symmetry_score` | FLOAT | yes | 0–100, bilateral only |
| `secondary_metrics` | JSON | yes | `{name: {"min": f, "max": f}}` |
| `masked_fraction` | FLOAT | no | share of NaN samples inside the rep |
| `is_valid` | BOOLEAN | no | |
| `invalid_reasons` | JSON | no | list of `RepInvalidReason`, `[]` when valid |
| `created_at` | UTCDateTime | no | |

Constraint: `UNIQUE(session_id, rep_index)`.

### 4.4.10 `session_deviations`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `session_id` | UUID | no | FK ON DELETE CASCADE |
| `rep_index` | INTEGER | yes | rep the deviation belongs to |
| `deviation_type` | VARCHAR(32) | no | `DeviationType` |
| `severity` | VARCHAR(8) | no | `Severity` |
| `joint` | VARCHAR(32) | no | e.g. `trunk`, `pelvis`, `shoulders`, `left_knee`, `shoulder` |
| `side` | VARCHAR(8) | yes | `left`/`right`/`both` |
| `start_ms`, `end_ms` | INTEGER | no | interval relative to session time axis |
| `measured_value` | FLOAT | no | peak measured value inside the interval |
| `expected_value` | FLOAT | no | threshold / target |
| `unit` | VARCHAR(8) | no | `deg` or `ms` |
| `description` | TEXT | no | human-readable clinical description (§6.7) |
| `created_at` | UTCDateTime | no | |

Indexes: `ix_dev_session_start(session_id, start_ms)`, `ix_dev_type_sev(deviation_type, severity)`.

### 4.4.11 `session_traces`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `session_id` | UUID | no | FK ON DELETE CASCADE, **UNIQUE** |
| `storage_backend` | VARCHAR(16) | no | `local_fs` |
| `storage_path` | VARCHAR(512) | no | relative to `TRACE_STORAGE_DIR` |
| `size_bytes` | INTEGER | no | |
| `sha256` | CHAR(64) | no | integrity check |
| `frame_count` | INTEGER | no | uniform samples in the traces |
| `fs_hz` | FLOAT | no | |
| `arrays` | JSON | no | list of array names stored |
| `created_at` | UTCDateTime | no | |

### 4.4.12 `doctor_feedback`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `session_id` | UUID | no | FK → `exercise_sessions.id` ON DELETE CASCADE |
| `doctor_id` | UUID | no | FK → `users.id` |
| `clinical_notes` | TEXT | no | 1–5000 chars |
| `form_corrections` | JSON | no | list of strings (≤ 10 items, ≤ 300 chars each) |
| `pain_flag` | BOOLEAN | no | default `false` |
| `pain_level` | INTEGER | yes | 0–10 |
| `effort_assessment` | VARCHAR(12) | yes | `EffortAssessment` |
| `follow_up_required` | BOOLEAN | no | default `false` |
| `plan_adjustments_applied` | JSON | no | `[{"plan_exercise_id", "changes": {field: {"from": v, "to": v}}}]`, `[]` if none |
| `created_at` | UTCDateTime | no | |

Indexes: `ix_feedback_session(session_id)`, `ix_feedback_doctor(doctor_id)`.

### 4.4.13 `notifications`

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | UUID | no | PK |
| `user_id` | UUID | no | FK → `users.id` ON DELETE CASCADE (recipient) |
| `type` | VARCHAR(24) | no | `NotificationType` |
| `severity` | VARCHAR(10) | no | `NotificationSeverity` |
| `title` | VARCHAR(160) | no | |
| `body` | TEXT | no | |
| `data` | JSON | no | `{"session_id"?, "plan_id"?, "feedback_id"?, "patient_id"?}` |
| `is_read` | BOOLEAN | no | default `false` |
| `read_at` | UTCDateTime | yes | |
| `created_at` | UTCDateTime | no | |

Index: `ix_notif_user_read_created(user_id, is_read, created_at DESC)`.

---
# 5. Complete API Endpoint Specification

All routes below are relative to `/api/v1` unless marked **(root)**. Role notation: `patient`, `doctor`, `admin`; a trailing `*` means *scoped* (see §1.7: `patient*` = own objects only, `doctor*` = actively assigned patients only; out-of-scope objects ⇒ `404`). Every protected endpoint requires `Authorization: Bearer <access_token>`; doctors additionally MUST be `is_verified=true` for **all clinical endpoints** (exercises create/update, plans, feedback, review queue, patient data) otherwise `403 DOCTOR_NOT_VERIFIED`.

## 5.0 Shared contracts

### 5.0.1 Error envelope and error-code catalogue

Every non-2xx response (including 401/403/404/405/413/422/500 and framework errors) MUST use:

```json
{
  "error_code": "VALIDATION_ERROR",
  "message": "Request validation failed.",
  "details": [{"loc": ["body", "email"], "msg": "value is not a valid email address", "type": "value_error"}],
  "timestamp": "2026-01-31T09:15:00.123Z",
  "request_id": "f3a1c6e2-0d9b-4c1e-9d63-6c3b4f1e7a10"
}
```

`details` is a list or object (or `null`). For unhandled exceptions `message` is generic (`"Internal server error."`) and `details` is `null` unless `DEBUG=true` in a non-production environment.

| HTTP | `error_code` | When |
|---|---|---|
| 400 | `WRONG_PASSWORD` | `change-password` with an incorrect current password |
| 401 | `NOT_AUTHENTICATED` | Missing/malformed `Authorization` header |
| 401 | `INVALID_CREDENTIALS` | Wrong email or password (identical message for both) |
| 401 | `INVALID_TOKEN` | Bad signature, wrong token `type`, revoked/reused refresh token, unknown user |
| 401 | `TOKEN_EXPIRED` | `exp` in the past |
| 403 | `FORBIDDEN` | Role not allowed for the route |
| 403 | `ACCOUNT_DISABLED` | `is_active=false` |
| 403 | `DOCTOR_NOT_VERIFIED` | Doctor performing clinical actions before admin verification |
| 404 | `NOT_FOUND` | Missing object **or** object outside caller's scope |
| 405 | `METHOD_NOT_ALLOWED` | Framework |
| 409 | `EMAIL_ALREADY_REGISTERED` | |
| 409 | `ASSIGNMENT_EXISTS` | Active assignment already present |
| 409 | `NOT_A_DOCTOR` | Verify/assign target is not a doctor |
| 409 | `CANNOT_DEACTIVATE_SELF` | Admin deactivating own account |
| 409 | `EXERCISE_CODE_EXISTS` | |
| 409 | `EXERCISE_INACTIVE` | Starting a session on a deactivated exercise |
| 409 | `EXERCISE_ALREADY_IN_PLAN` | |
| 409 | `PLAN_REQUIRES_EXERCISE` | Removing the last exercise of a plan |
| 409 | `PLAN_EXERCISE_HAS_SESSIONS` | Removing a plan exercise referenced by sessions |
| 409 | `PLAN_NOT_ACTIVE` | Plan not `active`, or today (UTC) outside `[start_date, end_date]` |
| 409 | `INVALID_PLAN_TRANSITION` | e.g. `completed` → `active` |
| 409 | `SESSION_ALREADY_IN_PROGRESS` | Patient already has an `in_progress` session |
| 409 | `INVALID_SESSION_STATE` | Any illegal transition (§1.6), e.g. batches into a finalized session |
| 409 | `BATCH_SEQUENCE_ERROR` | `batch_seq` is not `last_batch_seq + 1` (and not an idempotent replay) |
| 409 | `BATCH_CONFLICT` | Same `batch_seq` re-sent with different content |
| 409 | `SESSION_NOT_REVIEWABLE` | Feedback on a session that is not `completed` |
| 413 | `PAYLOAD_TOO_LARGE` | Body > `MAX_BODY_BYTES` or batch > `MAX_FRAMES_PER_BATCH` |
| 413 | `SESSION_FRAME_LIMIT_EXCEEDED` | Total frames > `MAX_FRAMES_PER_SESSION` |
| 422 | `VALIDATION_ERROR` | Pydantic/query/path validation |
| 422 | `MOTION_VALIDATION_FAILED` | Motion batch semantic validation (missing required joints, bad ranges, drop ratio) — `details` lists per-frame problems |
| 422 | `INSUFFICIENT_DATA_QUALITY` | Finalize with too few/low-quality frames (session becomes `failed`) |
| 500 | `ANALYSIS_FAILED` | Unexpected exception in the analysis pipeline (session becomes `failed`) |
| 500 | `INTERNAL_ERROR` | Anything unhandled |

### 5.0.2 Pagination

```python
class Page(BaseModel, Generic[T]):
    items: list[T]; total: int; limit: int; offset: int
```

### 5.0.3 Auth and user schemas

```python
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str                 # 8..72 bytes, ≥1 letter, ≥1 digit
    full_name: str                # 1..120
    role: Literal["patient", "doctor"]          # admin cannot self-register
    license_number: str | None = None           # REQUIRED when role == "doctor" (1..64)

class LoginRequest(BaseModel): email: EmailStr; password: str
class RefreshRequest(BaseModel): refresh_token: str
class ChangePasswordRequest(BaseModel): current_password: str; new_password: str

class UserRead(BaseModel):
    id: UUID; email: EmailStr; full_name: str; role: UserRole
    is_active: bool; is_verified: bool; license_number: str | None
    created_at: datetime; last_login_at: datetime | None

class TokenPair(BaseModel):
    access_token: str; refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int               # access token lifetime in seconds
    user: UserRead

class TokenValidation(BaseModel): valid: bool; user_id: UUID; role: UserRole; expires_at: datetime

class AdminUserCreate(RegisterRequest):          # role may also be "admin"
    role: UserRole
    is_verified: bool | None = None

class UserUpdate(BaseModel): full_name: str | None; license_number: str | None
class UserStatusUpdate(BaseModel): is_active: bool

class AssignmentCreate(BaseModel): doctor_id: UUID; patient_id: UUID
class AssignmentRead(BaseModel):
    id: UUID; doctor: UserRead; patient: UserRead; is_active: bool
    created_at: datetime; ended_at: datetime | None

class AssignedPatientSummary(BaseModel):
    patient: UserRead; assigned_at: datetime
    active_plans: int; last_session_at: datetime | None; pending_reviews: int
```

### 5.0.4 Exercise and plan schemas

```python
Landmark33 = Literal["nose","left_eye_inner", ..., "right_foot_index"]   # all 33 names, §6.1.1

class PrimaryAngle(BaseModel):
    name: str                                   # e.g. "shoulder_abduction"
    landmarks: tuple[Landmark33, Landmark33, Landmark33]   # (proximal, VERTEX, distal); ALL must start with "left_"
    requires_3d: bool = False

class SecondaryAngle(BaseModel):
    name: str
    landmarks: tuple[Landmark33, Landmark33, Landmark33]   # all "left_" prefixed

class CompensationRule(BaseModel):
    code: Literal["trunk_lateral_lean","trunk_forward_lean","hip_drop",
                  "shoulder_hike","knee_valgus","bilateral_asymmetry"]
    enabled: bool = True
    threshold_deg: float            # > 0
    min_duration_ms: int = 300      # 50..5000
    medium_factor: float = 1.25     # > 1
    high_factor: float = 1.75       # > medium_factor

class ExerciseCreate(BaseModel):
    code: str                       # ^[a-z0-9_]{3,64}$
    name: str; description: str
    body_region: BodyRegion; target_joints: list[str]
    laterality: Laterality
    recommended_camera_view: CameraView = "any"
    primary_angle: PrimaryAngle
    secondary_angles: list[SecondaryAngle] = []
    peak_direction: PeakDirection
    min_angle: float; max_angle: float; tolerance: float
    target_sets: int; target_reps: int
    target_rep_duration_ms: int; min_rep_duration_ms: int; max_rep_duration_ms: int
    allow_overshoot: bool = True
    min_visibility: float | None = None          # 0.1..0.95
    compensation_rules: list[CompensationRule] = []
```

Exercise validators (all violations ⇒ `422 VALIDATION_ERROR`):

- `0 ≤ min_angle < max_angle ≤ 180`; `0 < tolerance ≤ (max_angle − min_angle) / 2`.
- `1 ≤ target_sets ≤ 20`, `1 ≤ target_reps ≤ 100`.
- `0 < min_rep_duration_ms ≤ target_rep_duration_ms ≤ max_rep_duration_ms ≤ 30000`.
- Every angle landmark name is a valid MediaPipe name **and** starts with `left_` (mirroring defines the right side, §6.1.2); the three landmarks of one angle are distinct.
- Compensation rule `code`s are unique; `bilateral_asymmetry` only if `laterality == "bilateral"`; `trunk_forward_lean` requires `primary_angle.requires_3d == true` **or** is simply skipped at runtime when the session is `2D` (see §6.6) — creation is allowed either way.
- `target_joints` non-empty, each ≤ 32 chars.

```python
class ExerciseRead(ExerciseCreate):
    id: UUID
    required_landmarks: list[str]                # server-derived, §6.1.3
    target_peak_deg: float                       # max_angle if increase else min_angle
    rest_angle_deg: float                        # the other end
    target_rom_deg: float                        # max_angle - min_angle
    is_active: bool; created_by: UUID; created_at: datetime; updated_at: datetime

class ExerciseUpdate(BaseModel):                 # every field optional; validators run on the MERGED result
    ...

class PlanExerciseCreate(BaseModel):
    exercise_id: UUID
    order_index: int | None = None               # default: append (max+1)
    target_sets: int | None = None; target_reps: int | None = None
    min_angle: float | None = None; max_angle: float | None = None; tolerance: float | None = None
    target_rep_duration_ms: int | None = None
    min_rep_duration_ms: int | None = None; max_rep_duration_ms: int | None = None
    allow_overshoot: bool | None = None
    compensation_overrides: list[CompensationRule] | None = None
    notes: str | None = None                     # ≤ 1000

class PlanExerciseUpdate(BaseModel): ...        # same optional fields; `null` explicitly clears an override

class EffectiveTargets(BaseModel):               # result of merge(exercise, overrides); validated with the Exercise validators
    exercise_id: UUID; exercise_code: str; exercise_name: str
    laterality: Laterality; peak_direction: PeakDirection
    primary_angle: PrimaryAngle; secondary_angles: list[SecondaryAngle]
    min_angle: float; max_angle: float; tolerance: float
    target_peak_deg: float; rest_angle_deg: float; target_rom_deg: float
    target_sets: int; target_reps: int; expected_reps: int      # sets × reps
    target_rep_duration_ms: int; min_rep_duration_ms: int; max_rep_duration_ms: int
    allow_overshoot: bool; min_visibility: float | None
    compensation_rules: list[CompensationRule]                  # after applying overrides
    required_landmarks: list[str]

class PlanExerciseRead(BaseModel):
    id: UUID; order_index: int; exercise: ExerciseRead
    overrides: dict[str, Any]                    # only the non-null override fields
    effective: EffectiveTargets; notes: str | None

class Schedule(BaseModel): days_of_week: list[Literal["MON","TUE","WED","THU","FRI","SAT","SUN"]]   # unique, ≥ 1

class PlanCreate(BaseModel):
    patient_id: UUID
    doctor_id: UUID | None = None                # admin only; a doctor MUST omit it or send own id
    title: str                                   # 1..200
    clinical_notes: str | None = None            # ≤ 5000
    start_date: date; end_date: date | None = None     # end ≥ start
    schedule: Schedule
    status: PlanStatus = "active"
    exercises: list[PlanExerciseCreate]          # ≥ 1, unique exercise_id

class PlanUpdate(BaseModel):
    title: str | None; clinical_notes: str | None; start_date: date | None
    end_date: date | None; schedule: Schedule | None; status: PlanStatus | None

class PlanRead(BaseModel):
    id: UUID; patient_id: UUID; doctor_id: UUID; title: str; clinical_notes: str | None
    start_date: date; end_date: date | None; schedule: Schedule; status: PlanStatus
    version: int; exercises: list[PlanExerciseRead]; created_at: datetime; updated_at: datetime

class PlanSummary(BaseModel):                    # list view, no nested exercises
    id: UUID; patient_id: UUID; doctor_id: UUID; title: str; status: PlanStatus
    start_date: date; end_date: date | None; exercise_count: int; version: int

class AssignedTarget(BaseModel):                 # GET /patients/me/targets
    plan_id: UUID; plan_title: str; plan_exercise_id: UUID
    exercise: ExerciseRead; effective: EffectiveTargets; schedule: Schedule
```

### 5.0.5 Session and motion schemas

```python
class SessionStart(BaseModel):
    plan_id: UUID
    exercise_id: UUID
    coordinate_space: Literal["2D", "3D"]
    device_fps: float                            # 5..120
    landmark_source: Literal["image_normalized", "world_meters"] = "image_normalized"
    video_width_px: int | None = None            # REQUIRED (>0) when landmark_source == "image_normalized"
    video_height_px: int | None = None           # REQUIRED (>0) when landmark_source == "image_normalized"
    client_info: dict[str, Any] | None = None    # ≤ 2 KB serialised

class SessionStarted(BaseModel):                 # 201 response
    session: SessionRead
    effective_targets: EffectiveTargets
    required_landmarks: list[str]
    min_visibility: float
    max_frames_per_batch: int
    next_batch_seq: int                          # 0

class Landmark(BaseModel):
    x: float; y: float
    z: float = 0.0
    visibility: float = 1.0                      # 0..1
    # allow_inf_nan = False; image_normalized: x,y ∈ [-1, 2] (off-screen tolerance), z ∈ [-5, 5];
    # world_meters: x,y,z ∈ [-5, 5]

class Frame(BaseModel):
    frame_index: int                             # ≥ 0
    timestamp_ms: float                          # ≥ 0, client clock (e.g. performance.now())
    landmarks: dict[str, Landmark] | list[Landmark]
    # dict keys: MediaPipe names ("left_shoulder") or stringified indices ("11"); list: exactly 33 items in MediaPipe order.
    # Normalised by a validator into a canonical {name: Landmark} dict.

class MotionBatch(BaseModel):
    batch_seq: int                               # ≥ 0, strictly sequential per session
    frames: list[Frame]                          # 1..MAX_FRAMES_PER_BATCH

class DroppedFrame(BaseModel): frame_index: int; timestamp_ms: float; reason: Literal["duplicate_timestamp","out_of_order"]

class BatchAck(BaseModel):                       # 202 response
    session_id: UUID; batch_seq: int
    accepted_frames: int; dropped_frames: list[DroppedFrame]
    low_confidence_frames: int                   # accepted but ≥1 required landmark below min visibility
    gap_warnings: list[dict]                     # [{"after_timestamp_ms": f, "gap_ms": f}] gaps > MAX_GAP_MS inside/at start of batch
    total_frames: int; last_timestamp_ms: float
    duplicate_batch: bool                        # true when idempotent replay
    warnings: list[str]

class FinalizeRequest(BaseModel):                # body optional
    patient_pain_level: int | None = None        # 0..10
    patient_exertion: int | None = None          # 0..10 (Borg CR10)
    patient_notes: str | None = None             # ≤ 1000
```

### 5.0.6 Session read and analysis schemas

```python
class QualityReport(BaseModel):
    n_input_frames: int; n_dropped_duplicate: int; n_dropped_out_of_order: int
    n_low_confidence_frames: int; low_confidence_ratio: float
    n_gaps: int; max_gap_ms: float; masked_ratio: float
    effective_fps: float; duration_ms: int; usable_frames: int
    warnings: list[str]

class SessionRead(BaseModel):
    id: UUID; patient_id: UUID; plan_id: UUID; exercise_id: UUID; exercise_name: str
    status: SessionStatus; review_status: ReviewStatus; analysis_status: AnalysisStatus
    coordinate_space: str; device_fps: float
    started_at: datetime; finalized_at: datetime | None; reviewed_at: datetime | None
    frames_received: int; duration_ms: int | None; effective_fps: float | None
    quality: QualityReport | None
    targets: EffectiveTargets                    # snapshot taken at start
    summary: SessionSummary | None               # null until completed
    patient_reported: {"pain_level": int|None, "exertion": int|None, "notes": str|None}
    analysis_version: str | None; analysis_error: str | None

class SessionSummary(BaseModel):
    total_reps: int; valid_reps: int; invalid_reps: int; expected_reps: int
    completion_ratio: float; valid_rep_ratio: float
    rom: {"min_deg": float, "max_deg": float, "peak_to_peak_deg": float,
          "mean_rep_rom_deg": float, "mean_peak_angle_deg": float, "target_rom_deg": float}
    mean_rep_duration_ms: float | None; mean_peak_angular_velocity_deg_s: float | None
    symmetry_index: float | None                 # 0..100, null for unilateral
    deviation_counts: {"low": int, "medium": int, "high": int}; has_high_severity: bool
    scores: {"overall": float, "valid_reps": float, "rom_accuracy": float,
             "symmetry": float | None, "posture_penalty": float, "band": str}
    warnings: list[str]

class RepetitionRead(BaseModel):
    rep_index: int; set_index: int; start_ms: int; peak_ms: int; end_ms: int; duration_ms: int
    start_angle_deg: float; peak_angle_deg: float; end_angle_deg: float; rom_deg: float
    peak_error_deg: float; max_angular_velocity_deg_s: float; mean_angular_velocity_deg_s: float
    symmetry_score: float | None; secondary_metrics: dict | None; masked_fraction: float
    is_valid: bool; invalid_reasons: list[RepInvalidReason]

class DeviationRead(BaseModel):
    id: UUID; rep_index: int | None; deviation_type: DeviationType; severity: Severity
    joint: str; side: Literal["left","right","both"] | None
    start_ms: int; end_ms: int; measured_value: float; expected_value: float
    unit: Literal["deg","ms"]; description: str

class SessionAnalysisRead(BaseModel):            # finalize response and GET /sessions/{id}/analysis
    session: SessionRead
    repetitions: list[RepetitionRead]
    deviations: list[DeviationRead]              # ordered by start_ms

class TraceRead(BaseModel):
    session_id: UUID; fs_hz: float; n_points: int; downsampled: bool
    t_ms: list[float]
    series: dict[str, list[float | None]]        # NaN -> null; names from §6.9.4
    units: dict[str, str]
```

### 5.0.7 Progress, feedback and notification schemas

```python
class ProgressReport(BaseModel):
    patient_id: UUID
    range: {"from": date, "to": date, "granularity": Literal["day","week","month"], "timezone": "UTC"}
    filters: {"exercise_id": UUID | None, "plan_id": UUID | None}
    totals: {"sessions_completed": int, "sessions_failed": int, "sessions_aborted": int,
             "total_reps": int, "valid_reps": int, "active_days": int}
    adherence: {"expected_sessions": int, "completed_sessions": int, "session_adherence_rate": float,
                "prescribed_reps": int, "valid_reps": int, "rep_completion_rate": float}
    rom_trend: list[{"period_start": date, "sessions": int, "mean_peak_angle_deg": float,
                     "mean_rep_rom_deg": float, "max_rom_deg": float, "target_rom_deg": float, "pct_of_target": float}]
    accuracy_trend: list[{"period_start": date, "sessions": int, "mean_score": float, "mean_valid_rep_ratio": float}]
    symmetry_trend: list[{"period_start": date, "sessions": int, "mean_symmetry_index": float | None}]
    deviation_trends: list[{"deviation_type": DeviationType, "total_events": int, "high_severity_events": int,
                            "series": list[{"period_start": date, "events_per_session": float, "high_severity_events": int}],
                            "slope_per_period": float | None, "change_pct_first_to_last": float | None,
                            "trend": Literal["improving","stable","worsening","insufficient_data"]}]
    per_exercise: list[{"exercise_id": UUID, "exercise_name": str, "sessions": int, "mean_score": float,
                        "rom_change_deg": float | None}]
    trend_summary: {"score_slope_per_period": float | None, "rom_slope_per_period_deg": float | None}

class AdminOverview(BaseModel):
    users_by_role: dict[str, int]; unverified_doctors: int; active_assignments: int
    sessions_by_status: dict[str, int]; sessions_last_7_days: int; pending_reviews: int
    high_severity_pending: int; unread_notifications: int

class PlanAdjustment(BaseModel):                 # at least one field besides plan_exercise_id MUST be set
    plan_exercise_id: UUID
    target_sets: int | None = None; target_reps: int | None = None
    min_angle: float | None = None; max_angle: float | None = None; tolerance: float | None = None
    target_rep_duration_ms: int | None = None
    min_rep_duration_ms: int | None = None; max_rep_duration_ms: int | None = None

class FeedbackCreate(BaseModel):
    clinical_notes: str                          # 1..5000
    form_corrections: list[str] = []             # ≤ 10 items, each ≤ 300
    pain_flag: bool = False
    pain_level: int | None = None                # 0..10
    effort_assessment: EffortAssessment | None = None
    follow_up_required: bool = False
    plan_adjustments: list[PlanAdjustment] = []  # ≤ 10

class FeedbackRead(BaseModel):
    id: UUID; session_id: UUID; doctor: {"id": UUID, "full_name": str}
    clinical_notes: str; form_corrections: list[str]; pain_flag: bool; pain_level: int | None
    effort_assessment: EffortAssessment | None; follow_up_required: bool
    plan_adjustments_applied: list[dict]; created_at: datetime
    updated_targets: list[EffectiveTargets]      # effective targets after applying adjustments (empty if none)

class NotificationRead(BaseModel):
    id: UUID; type: NotificationType; severity: NotificationSeverity
    title: str; body: str; data: dict[str, str]
    is_read: bool; read_at: datetime | None; created_at: datetime
```

---

## 5.1 Auth & token management — `/auth`

| # | Method | Route | Role | Request | Success | Errors |
|---|---|---|---|---|---|---|
| A1 | POST | `/auth/register` | public | `RegisterRequest` | `201 UserRead` (doctor ⇒ `is_verified=false`) | 409 `EMAIL_ALREADY_REGISTERED`, 422 |
| A2 | POST | `/auth/login` | public | `LoginRequest` | `200 TokenPair`; sets `last_login_at` | 401 `INVALID_CREDENTIALS`, 403 `ACCOUNT_DISABLED` |
| A3 | POST | `/auth/token` | public | OAuth2 password **form** (`username`=email, `password`) | `200 TokenPair` (exists so Swagger *Authorize* works) | same as A2 |
| A4 | POST | `/auth/refresh` | public | `RefreshRequest` | `200 TokenPair` — **rotation**: old refresh token is revoked and linked via `replaced_by_jti` | 401 `INVALID_TOKEN` / `TOKEN_EXPIRED`, 403 `ACCOUNT_DISABLED` |
| A5 | POST | `/auth/logout` | any | `RefreshRequest` | `204` (revokes that refresh token; idempotent) | 401 |
| A6 | GET | `/auth/validate` | any | — | `200 TokenValidation` | 401 |
| A7 | GET | `/auth/me` | any | — | `200 UserRead` | 401 |
| A8 | POST | `/auth/change-password` | any | `ChangePasswordRequest` | `204`; revokes **all** refresh tokens of the user | 400 `WRONG_PASSWORD`, 422 |

Rules:
- Access token claims: `sub`, `role`, `type="access"`, `jti`, `iat`, `exp`. Refresh token claims: same with `type="refresh"`.
- `get_current_user` MUST reload the user from the DB on every request and reject `is_active=false` (`403 ACCOUNT_DISABLED`), so deactivation is immediate.
- **Refresh reuse detection:** presenting an already-revoked refresh token revokes **all** refresh tokens of that user, logs `auth.refresh.reuse_detected` (warning) and returns `401 INVALID_TOKEN`.
- Login MUST NOT reveal whether the email exists (same error, and a dummy bcrypt verification when the user is unknown to equalise timing).
- Every failed authentication MUST be logged (`auth.login.failure`, `auth.token.invalid`) without secrets.

## 5.2 Users & doctor–patient assignments

| # | Method | Route | Role | Request | Success | Errors |
|---|---|---|---|---|---|---|
| U1 | GET | `/users` | admin | query: `role`, `is_active`, `is_verified`, `q` (email/name contains), `limit`, `offset` | `200 Page[UserRead]` | 403 |
| U2 | POST | `/users` | admin | `AdminUserCreate` | `201 UserRead` | 409 `EMAIL_ALREADY_REGISTERED`, 422 |
| U3 | GET | `/users/{user_id}` | admin (any); doctor* (self or assigned patients); patient* (self) | — | `200 UserRead` | 404 |
| U4 | PATCH | `/users/{user_id}` | admin (any); any role on self | `UserUpdate` (self cannot change role/active/verified) | `200 UserRead` | 404, 422 |
| U5 | PATCH | `/users/{user_id}/status` | admin | `UserStatusUpdate` | `200 UserRead`; deactivation revokes all refresh tokens | 404, 409 `CANNOT_DEACTIVATE_SELF` |
| U6 | POST | `/users/{user_id}/verify` | admin | — | `200 UserRead` (`is_verified=true`) + notification `doctor_verified` | 404, 409 `NOT_A_DOCTOR` |
| U7 | POST | `/assignments` | admin | `AssignmentCreate` | `201 AssignmentRead` (re-activates an ended pair); notifies doctor & patient (`assignment_created`) | 404 (user missing or wrong role), 409 `ASSIGNMENT_EXISTS`, 409 `DOCTOR_NOT_VERIFIED` |
| U8 | GET | `/assignments` | admin (all; filters `doctor_id`, `patient_id`, `is_active`); doctor* / patient* (own) | pagination | `200 Page[AssignmentRead]` | 403 |
| U9 | DELETE | `/assignments/{assignment_id}` | admin | — | `204` (sets `is_active=false`, `ended_at=now`) | 404 |
| U10 | GET | `/doctors/me/patients` | doctor | `q`, pagination | `200 Page[AssignedPatientSummary]` | 403 |
| U11 | GET | `/patients/me/doctors` | patient | — | `200 list[UserRead]` (assigned doctors) | 403 |

## 5.3 Exercises catalog & rehabilitation plans

### Exercises

| # | Method | Route | Role | Request | Success | Errors |
|---|---|---|---|---|---|---|
| E1 | POST | `/exercises` | doctor (verified), admin | `ExerciseCreate` | `201 ExerciseRead` (server derives `required_landmarks`, `created_by`) | 403, 409 `EXERCISE_CODE_EXISTS`, 422 |
| E2 | GET | `/exercises` | any | `q`, `body_region`, `laterality`, `is_active` (default `true`; only doctor/admin may request `false`/all), pagination | `200 Page[ExerciseRead]` | |
| E3 | GET | `/exercises/{exercise_id}` | any (patients may read an inactive exercise only if it is in one of their plans) | — | `200 ExerciseRead` | 404 |
| E4 | PATCH | `/exercises/{exercise_id}` | admin (any), doctor (own) | `ExerciseUpdate` | `200 ExerciseRead`; affects **future** sessions only (sessions keep their `targets_snapshot`) | 403, 404, 422 |
| E5 | DELETE | `/exercises/{exercise_id}` | admin (any), doctor (own) | — | `204` (soft: `is_active=false`) | 404 |

### Plans

| # | Method | Route | Role | Request | Success | Errors |
|---|---|---|---|---|---|---|
| P1 | POST | `/plans` | doctor* (assigned patient), admin | `PlanCreate` | `201 PlanRead`; notifies patient `plan_created` | 403, 404 (patient/exercise out of scope), 422 |
| P2 | GET | `/plans` | patient* (own), doctor* (assigned), admin (all) | `patient_id`, `status`, `doctor_id` (admin), pagination | `200 Page[PlanSummary]` | |
| P3 | GET | `/plans/{plan_id}` | patient* (own), doctor*, admin | — | `200 PlanRead` | 404 |
| P4 | PATCH | `/plans/{plan_id}` | doctor*, admin | `PlanUpdate` | `200 PlanRead`; `version += 1`; notifies patient `plan_updated` | 404, 409 `INVALID_PLAN_TRANSITION`, 422 |
| P5 | POST | `/plans/{plan_id}/exercises` | doctor*, admin | `PlanExerciseCreate` | `201 PlanExerciseRead`; `version += 1` | 404, 409 `EXERCISE_ALREADY_IN_PLAN`, 422 |
| P6 | PATCH | `/plans/{plan_id}/exercises/{plan_exercise_id}` | doctor*, admin | `PlanExerciseUpdate` | `200 PlanExerciseRead`; `version += 1`; notifies patient | 404, 422 |
| P7 | DELETE | `/plans/{plan_id}/exercises/{plan_exercise_id}` | doctor*, admin | — | `204` | 404, 409 `PLAN_REQUIRES_EXERCISE`, 409 `PLAN_EXERCISE_HAS_SESSIONS` |
| P8 | PUT | `/plans/{plan_id}/exercises/order` | doctor*, admin | `{"ordered_plan_exercise_ids": [UUID, ...]}` (must be a permutation) | `200 PlanRead` | 404, 422 |
| P9 | GET | `/patients/me/plans` | patient | `status` = `active` (default) \| `paused` \| `completed` \| `all`, pagination | `200 Page[PlanRead]` (active **and** historical) | 403 |
| P10 | GET | `/patients/me/plans/{plan_id}` | patient | — | `200 PlanRead` | 404 |
| P11 | GET | `/patients/me/targets` | patient | — | `200 list[AssignedTarget]` — all exercises of `active` plans whose date range contains today (UTC), with fully resolved `effective` targets | 403 |

Plan rules:
- Plan status transitions: `active ↔ paused`, `active|paused → completed`; `completed` is terminal (`409 INVALID_PLAN_TRANSITION`).
- A doctor MUST be **actively assigned** to `patient_id` to create/read/update plans for that patient (any assigned doctor, not only the author). Admin creating a plan MUST pass `doctor_id` of an actively assigned doctor of that patient (`422` otherwise).
- Plan overrides are merged with the exercise defaults by `plan_service.resolve_effective_targets`; the merged values MUST pass the exercise validators (`422` with the failing field if not).
- `PlanRead.version` is bumped by P4–P8 and by feedback plan adjustments (§5.6).

## 5.4 Sessions & motion data ingestion — `/sessions`

| # | Method | Route | Role | Request | Success | Errors |
|---|---|---|---|---|---|---|
| S1 | POST | `/sessions/start` | patient | `SessionStart` | `201 SessionStarted` | 404 (plan/exercise not own/not in plan), 409 `PLAN_NOT_ACTIVE`, `EXERCISE_INACTIVE`, `SESSION_ALREADY_IN_PROGRESS`, 422 |
| S2 | POST | `/sessions/{session_id}/batches` | patient* | `MotionBatch` | `202 BatchAck` | 404, 409 `INVALID_SESSION_STATE` / `BATCH_SEQUENCE_ERROR` / `BATCH_CONFLICT`, 413, 422 `MOTION_VALIDATION_FAILED` |
| S3 | POST | `/sessions/{session_id}/finalize` | patient* | `FinalizeRequest` (optional body) | `200 SessionAnalysisRead` | 404, 409 `INVALID_SESSION_STATE`, 422 `INSUFFICIENT_DATA_QUALITY`, 500 `ANALYSIS_FAILED` |
| S4 | POST | `/sessions/{session_id}/abort` | patient* | — | `200 SessionRead` | 404, 409 |
| S5 | GET | `/sessions` | patient* (own), doctor* (assigned; default `status=completed`), admin | `patient_id`, `plan_id`, `exercise_id`, `status`, `review_status`, `has_high_severity`, `from`, `to` (dates, applied to `finalized_at`, falling back to `started_at`), `sort` (`started_at`\|`finalized_at`\|`score_overall`, default `finalized_at`), `order` (`asc`\|`desc`, default `desc`), pagination | `200 Page[SessionRead]` | |
| S6 | GET | `/sessions/{session_id}` | patient*, doctor*, admin | — | `200 SessionRead` | 404 |
| S7 | GET | `/sessions/{session_id}/analysis` | patient*, doctor*, admin | — | `200 SessionAnalysisRead` (session + all reps + all deviations) | 404, 409 `INVALID_SESSION_STATE` if not `completed` |
| S8 | GET | `/sessions/{session_id}/repetitions` | patient*, doctor*, admin | — | `200 list[RepetitionRead]` ordered by `rep_index` | 404 |
| S9 | GET | `/sessions/{session_id}/deviations` | patient*, doctor*, admin | `severity`, `deviation_type`, `rep_index` | `200 list[DeviationRead]` ordered by `start_ms` | 404 |
| S10 | GET | `/sessions/{session_id}/trace` | patient*, doctor*, admin | `max_points` (default 1000, 10–5000), `series` (comma list, default `angle_primary,angular_velocity`) | `200 TraceRead` (uniformly strided down-sampling) | 404 (incl. no trace), 422 unknown series |

### 5.4.1 Start-of-session rules (S1)

1. Plan must belong to the caller, be `active`, and `start_date ≤ today(UTC) ≤ end_date (if set)`; else `404`/`409 PLAN_NOT_ACTIVE`.
2. `exercise_id` must be part of the plan (`404` otherwise) and the exercise `is_active` (`409 EXERCISE_INACTIVE`).
3. Lazy sweep: before the check, abort the patient's `in_progress` sessions idle > `SESSION_IDLE_TIMEOUT_MINUTES`, and fail `finalizing` sessions older than 5 minutes. Then, if another `in_progress` session remains ⇒ `409 SESSION_ALREADY_IN_PROGRESS`.
4. Resolve `EffectiveTargets` and store them in `targets_snapshot`. Later plan edits never change this session.
5. `landmark_source='image_normalized'` requires `video_width_px` and `video_height_px` (needed for aspect-ratio correction, §6.2 step P4).
6. Log `session.started`.

### 5.4.2 Batch validation rules (S2) — normative

Processing order inside `motion_ingestion.ingest_batch` (all inside one DB transaction; a rejected batch changes nothing):

| # | Check | Outcome |
|---|---|---|
| 1 | Session exists, belongs to caller, `status == in_progress` | else `404` / `409 INVALID_SESSION_STATE` |
| 2 | Body size ≤ `MAX_BODY_BYTES`; `len(frames) ≤ MAX_FRAMES_PER_BATCH` | else `413 PAYLOAD_TOO_LARGE` |
| 3 | `session.frames_received + len(frames) ≤ MAX_FRAMES_PER_SESSION` | else `413 SESSION_FRAME_LIMIT_EXCEEDED` |
| 4 | Pydantic structure: types, finite numbers, `visibility ∈ [0,1]`, coordinate ranges (see `Landmark`), landmark list length 33 / known keys | else `422 VALIDATION_ERROR` (whole batch) |
| 5 | **Batch sequence / idempotency:** `batch_seq == last_batch_seq + 1` ⇒ proceed. `batch_seq ≤ last_batch_seq` and a stored batch with identical `content_sha256` ⇒ return the original ack with `duplicate_batch=true` (no state change). Same `batch_seq` but different hash ⇒ `409 BATCH_CONFLICT`. Any other value (gap/ahead) ⇒ `409 BATCH_SEQUENCE_ERROR` (`details.expected_batch_seq`). | |
| 6 | **Required joints:** every frame MUST contain every name in `required_landmarks` of the exercise. A frame missing any ⇒ the **entire batch** is rejected `422 MOTION_VALIDATION_FAILED` with `details=[{"frame_index": i, "missing_landmarks": [...]}]` (client bug, not a tracking problem). | |
| 7 | **Ordering:** stable-sort frames of the batch by `(timestamp_ms, frame_index)`. Drop a frame (reason `duplicate_timestamp`) if its `timestamp_ms` equals the previously accepted frame's; drop (reason `out_of_order`) if it is ≤ the session's `last_timestamp_ms` from previous batches or earlier than the previous accepted frame. | dropped frames reported in `BatchAck.dropped_frames` |
| 8 | **Drop ratio:** if dropped / received `> BATCH_MAX_DROP_RATIO` ⇒ reject whole batch `422 MOTION_VALIDATION_FAILED` (`details.reason="TOO_MANY_DROPPED_FRAMES"`). If no frame survives ⇒ same error. | |
| 9 | **Confidence:** a frame is *low-confidence* when any **required** landmark has `visibility < min_visibility` (exercise value or `MIN_LANDMARK_VISIBILITY`). Low-confidence frames are **accepted and stored** (masking/interpolation happens at preprocessing, §6.2) and counted in `low_confidence_frames`. | |
| 10 | **Gaps:** if the time between consecutive accepted frames (including the boundary with the previous batch's last frame) exceeds `MAX_GAP_MS`, add an entry to `gap_warnings`. Gaps never reject a batch. | |
| 11 | Persist `SessionBatch` (gzip JSON of accepted frames in canonical name form), update `frames_received`, `last_batch_seq`, `first_timestamp_ms` (first batch only), `last_timestamp_ms`, `last_batch_at`; commit; log `session.batch.accepted`. | `202 BatchAck` |

`details` on every `MOTION_VALIDATION_FAILED` MUST be machine-readable (list of objects) and capped at 50 entries.

### 5.4.3 Finalize flow (S3) — normative

1. Compare-and-set `in_progress → finalizing` (`409 INVALID_SESSION_STATE` if it fails). Store optional patient-reported values.
2. Load all `session_batches` ordered by `batch_seq`; decompress; build frame arrays. Zero frames ⇒ `failed` + `422 INSUFFICIENT_DATA_QUALITY`.
3. `preprocessing.preprocess(...)` (§6.2) ⇒ `PreparedSeries` + `QualityReport`. Quality gate failures ⇒ session `failed`, `analysis_status=failed`, `analysis_error=<reason>`, `422 INSUFFICIENT_DATA_QUALITY` (`details` = the quality report).
4. `biomechanics.analyze(...)` executed in a worker thread (`run_in_threadpool`). Any exception ⇒ session `failed`, log `analysis.run.failed` with stack trace, `500 ANALYSIS_FAILED`.
5. Persist summary columns, `session_repetitions`, `session_deviations`, trace artefact (`TraceStore.save` + `session_traces` row), set `status=completed`, `analysis_status=succeeded`, `analysis_version`, `review_status=pending`, `finalized_at`.
6. Create `session_completed` notification for **each active assigned doctor** (§5.6), commit, then push via WebSocket.
7. If `PURGE_RAW_BATCHES_AFTER_ANALYSIS=true` set `payload_gz = NULL` for the session's batches.
8. Return `200 SessionAnalysisRead`.

### 5.4.4 Examples

`POST /api/v1/sessions/start`

```json
{ "plan_id": "7f0c…", "exercise_id": "a21e…", "coordinate_space": "2D", "device_fps": 30,
  "landmark_source": "image_normalized", "video_width_px": 1280, "video_height_px": 720 }
```

`POST /api/v1/sessions/{id}/batches` (shortened: a real frame MUST contain **all** `required_landmarks`)

```json
{
  "batch_seq": 0,
  "frames": [
    { "frame_index": 0, "timestamp_ms": 10234.5,
      "landmarks": {
        "left_shoulder":  {"x": 0.58, "y": 0.30, "z": -0.02, "visibility": 0.99},
        "right_shoulder": {"x": 0.42, "y": 0.30, "z": -0.02, "visibility": 0.99},
        "left_elbow":     {"x": 0.60, "y": 0.45, "z": -0.03, "visibility": 0.97},
        "right_elbow":    {"x": 0.40, "y": 0.45, "z": -0.03, "visibility": 0.97},
        "left_hip":       {"x": 0.55, "y": 0.62, "z":  0.00, "visibility": 0.99},
        "right_hip":      {"x": 0.45, "y": 0.62, "z":  0.00, "visibility": 0.99}
      } }
  ]
}
```

`202` response:

```json
{ "session_id": "c9d0…", "batch_seq": 0, "accepted_frames": 1, "dropped_frames": [],
  "low_confidence_frames": 0, "gap_warnings": [], "total_frames": 1, "last_timestamp_ms": 10234.5,
  "duplicate_batch": false, "warnings": [] }
```

`200` finalize response (shortened):

```json
{ "session": { "id": "c9d0…", "status": "completed", "review_status": "pending",
    "summary": { "total_reps": 10, "valid_reps": 8, "invalid_reps": 2, "expected_reps": 10,
      "completion_ratio": 1.0, "valid_rep_ratio": 0.8,
      "rom": { "min_deg": 9.8, "max_deg": 151.2, "peak_to_peak_deg": 141.4, "mean_rep_rom_deg": 128.6,
               "mean_peak_angle_deg": 147.9, "target_rom_deg": 130.0 },
      "symmetry_index": 93.5, "deviation_counts": {"low": 3, "medium": 3, "high": 1}, "has_high_severity": true,
      "scores": { "overall": 77.9, "valid_reps": 80.0, "rom_accuracy": 94.1, "symmetry": 93.5,
                  "posture_penalty": 9.0, "band": "good" }, "warnings": [] } },
  "repetitions": [ { "rep_index": 1, "set_index": 1, "start_ms": 420, "peak_ms": 2150, "end_ms": 3980,
                     "duration_ms": 3560, "peak_angle_deg": 149.3, "is_valid": true, "invalid_reasons": [] } ],
  "deviations": [ { "rep_index": 4, "deviation_type": "trunk_lateral_lean", "severity": "high",
                    "joint": "trunk", "start_ms": 14800, "end_ms": 15900, "measured_value": 23.1,
                    "expected_value": 12.0, "unit": "deg",
                    "description": "Trunk lateral lean of 23.1° (limit 12.0°) during repetition 4 between 14.8 s and 15.9 s." } ] }
```

## 5.5 Analytics & longitudinal progress

| # | Method | Route | Role | Request | Success | Errors |
|---|---|---|---|---|---|---|
| G1 | GET | `/patients/{patient_id}/progress` | patient* (id must be self), doctor*, admin | `from` (date, default today−90d), `to` (default today), `exercise_id`, `plan_id`, `granularity` = `day`\|`week`\|`month` (default `week`) | `200 ProgressReport` | 404, 422 (`from > to`, range > 366 days) |
| G2 | GET | `/patients/me/progress` | patient | same query | `200 ProgressReport` | 403 |
| G3 | GET | `/admin/overview` | admin | — | `200 AdminOverview` | 403 |

### 5.5.1 Aggregation rules (normative — implemented in `progress_service.py`)

Data source: lightweight summary columns of `exercise_sessions` with `status='completed'` and `finalized_at` in range, plus `session_deviations` counts joined per session. **Grouping is performed in Python** (dialect-independent) after fetching rows — never load traces or `payload_gz`.

- **Period key** (UTC date of `finalized_at`): `day` → the date; `week` → ISO week Monday; `month` → first day of month. Periods with no sessions are **omitted** from series.
- **ROM trend:** per period → `mean_peak_angle_deg` = mean of sessions' `mean_peak_angle_deg`; `mean_rep_rom_deg` = mean of `mean_rep_rom_deg`; `max_rom_deg` = max of `rom_p2p_deg`; `target_rom_deg` = mean of `target_rom_deg`; `pct_of_target = 100 × mean_rep_rom_deg / target_rom_deg`.
- **Accuracy trend:** mean `score_overall` and mean `valid_rep_ratio`. **Symmetry trend:** mean `symmetry_index` over sessions where it is not null (`null` if none).
- **Adherence:**
  - For every plan of the patient (matching `plan_id` filter) with `status ∈ {active, completed}` (paused plans excluded), count scheduled days: dates `d` in `[max(from, plan.start_date), min(to, plan.end_date or to, today)]` whose weekday ∈ `schedule.days_of_week`.
  - `expected_sessions = Σ_plans scheduled_days × (number of plan exercises matching the optional `exercise_id` filter)`.
  - `completed_sessions` = completed sessions in range (matching filters) whose `(plan_id, exercise_id)` belongs to a counted plan.
  - `session_adherence_rate = min(1, completed_sessions / expected_sessions)` (`0` if `expected_sessions == 0`).
  - `prescribed_reps = Σ expected_reps` of those completed sessions; `valid_reps = Σ valid_reps`; `rep_completion_rate = min(1, valid_reps / prescribed_reps)`.
- **Deviation trends:** one entry per `deviation_type` present. `events_per_session` = events in period / sessions in period. `slope_per_period` = slope of `numpy.polyfit(period_index, events_per_session, 1)` (needs ≥ 3 periods, else `null`). `change_pct_first_to_last = 100 × (last − first) / first` (`null` if first = 0 or < 2 periods). `trend`: `insufficient_data` if < 2 periods; `improving` if change ≤ −10 %; `worsening` if ≥ +10 %; else `stable`.
- **per_exercise:** sessions, mean score, `rom_change_deg = last_period.mean_rep_rom_deg − first_period.mean_rep_rom_deg`.
- **trend_summary:** polyfit slopes of period `mean_score` and `mean_rep_rom_deg` (needs ≥ 3 periods).
- All floats rounded to 2 decimals in responses.

## 5.6 Clinical feedback & notifications

### 5.6.1 Feedback and review

| # | Method | Route | Role | Request | Success | Errors |
|---|---|---|---|---|---|---|
| F1 | POST | `/sessions/{session_id}/feedback` | doctor* (verified) | `FeedbackCreate` | `201 FeedbackRead`; applies plan adjustments atomically; sets `review_status='reviewed'`, `reviewed_at`; notifies patient | 403, 404, 409 `SESSION_NOT_REVIEWABLE`, 422 |
| F2 | GET | `/sessions/{session_id}/feedback` | patient*, doctor*, admin | — | `200 list[FeedbackRead]` newest first | 404 |
| F3 | GET | `/doctors/me/review-queue` | doctor | `review_status` (default `pending`; `reviewed`\|`all`), `patient_id`, `has_high_severity`, pagination | `200 Page[SessionRead]` sorted `has_high_severity DESC, finalized_at ASC` | 403 |
| F4 | GET | `/patients/me/feedback` | patient | pagination | `200 Page[FeedbackRead]` newest first | 403 |

Feedback rules:
- Session must be `completed` (`409 SESSION_NOT_REVIEWABLE`) and the patient must be actively assigned to the caller (`404` otherwise).
- Multiple feedback entries per session are allowed; the first sets `review_status='reviewed'`.
- Each `PlanAdjustment.plan_exercise_id` MUST belong to **the session's plan** (`422 VALIDATION_ERROR`, `details` names the id). Adjustments are merged into the plan-exercise override columns; the merged result MUST pass the exercise validators (`422` otherwise and **nothing** is applied — one transaction). On success: `plan.version += 1`, `plan_adjustments_applied` stores `{plan_exercise_id, changes:{field:{from,to}}}` (`from`/`to` are the **effective** values before/after), and `updated_targets` is returned.
- Adjustments never alter completed sessions (their `targets_snapshot` is immutable).

### 5.6.2 Notifications

| # | Method | Route | Role | Request | Success | Errors |
|---|---|---|---|---|---|---|
| N1 | GET | `/notifications` | any | `unread_only` (bool), `type`, `since` (ISO datetime, `created_at > since`, for polling), pagination | `200 Page[NotificationRead]` newest first (own only) | 401 |
| N2 | GET | `/notifications/unread-count` | any | — | `200 {"unread_count": int}` | |
| N3 | POST | `/notifications/{notification_id}/read` | any (own) | — | `200 NotificationRead` | 404 |
| N4 | POST | `/notifications/read-all` | any | — | `200 {"updated": int}` | |
| N5 | WS | **(root)** `/ws/notifications?token=<access_token>` | any | — | real-time push, see below | close 4401 / 4403 |

**Event matrix (all rows persist a `notifications` row first, then push):**

| Event | Recipient(s) | `type` | `severity` | `data` | Title / body template |
|---|---|---|---|---|---|
| Session finalized `completed` | every **active assigned doctor** of the patient | `session_completed` | `critical` if any `high` deviation; else `warning` if any `medium` deviation **or** `patient_pain_level ≥ 7`; else `info` | `session_id`, `patient_id` | `"{patient} completed {exercise}"` / `"Score {score}/100, {valid}/{total} valid reps, {high} high-severity deviation(s)."` |
| Feedback submitted | the patient | `feedback_received` | `warning` if `pain_flag` or `follow_up_required`, else `info` | `session_id`, `feedback_id` | `"New feedback from Dr. {name}"` |
| Feedback with plan adjustments / any plan edit (P4–P8) | the patient | `plan_updated` | `info` | `plan_id` | `"Your plan '{title}' was updated"` |
| Plan created (P1) | the patient | `plan_created` | `info` | `plan_id` | `"New rehabilitation plan: {title}"` |
| Assignment created (U7) | doctor and patient | `assignment_created` | `info` | `patient_id` / `doctor_id` | |
| Doctor verified (U6) | that doctor | `doctor_verified` | `info` | | |

**WebSocket protocol (`/ws/notifications`)**

- Authenticate with the **access token** in the `token` query parameter (browsers cannot set headers). The server **accepts** the connection first, then on failure sends `{"type":"error","error_code":"INVALID_TOKEN"}` and closes with code **4401** (invalid/expired) or **4403** (inactive account) so browsers receive a close code.
- Server → client messages (JSON text frames):
  - `{"type":"hello","unread_count":3,"server_time":"2026-01-31T09:15:00Z"}` — immediately after accept.
  - `{"type":"notification","data":<NotificationRead>}` — on every new notification for the user.
  - `{"type":"ping","ts":"…"}` — every `WS_HEARTBEAT_SECONDS`.
- Client → server messages:
  - `{"type":"pong"}`; `{"type":"ack","notification_id":"<uuid>"}` (marks that notification read).
- A user may hold several simultaneous connections. Dead sockets are removed on send failure. The registry is **in-process** (single Uvicorn worker); REST polling (`GET /notifications?since=…`) is the guaranteed fallback and is the multi-worker strategy (documented limitation, §1.2).
- Notifications are **always persisted before** being pushed; a push failure never fails the originating request.

## 5.7 System endpoints **(root)**

| Method | Route | Role | Success |
|---|---|---|---|
| GET | `/health` | public | `200 {"status":"ok","version":"<app version>"}` (liveness) |
| GET | `/health/ready` | public | `200 {"status":"ready","database":"ok"}`; `503 {"status":"unavailable","database":"error"}` using the standard envelope |

---
# 6. Biomechanical Engine Specification

The pipeline has two **pure** modules (no I/O, deterministic, NumPy/SciPy only):

```text
frames (from session_batches)
   │
   ▼  app/services/preprocessing.py  (Phase 3)
 P1 assemble ─ P2 order check ─ P3 time rebase ─ P4 unit/aspect conversion ─ P5 visibility mask
 ─ P6 uniform resampling (30 Hz, gap-limited) ─ P7 translation/scale normalisation ─ P8 quality gate
   │                                  ──► PreparedSeries + QualityReport
   ▼  app/services/biomechanics.py  (Phase 4)
 B1 smoothing (Savitzky–Golay | Butterworth) ─ B2 joint angles & angular velocity ─ B3 primary signal
 ─ B4 repetition segmentation (find_peaks) ─ B5 rep metrics & validity ─ B6 compensation metrics & deviations
 ─ B7 rep-level deviations (ROM, cadence) ─ B8 scoring
   │
   ▼  AnalysisResult  ──► persisted by session_service (summary columns, reps, deviations, trace .npz)
```

Coordinates: `x` right, `y` **down** (image convention), `z` depth. Every formula below is orientation-robust (uses absolute values where the sign of an axis could differ between camera set-ups).

## 6.1 Landmarks

### 6.1.1 MediaPipe Pose landmark names (index → name)

`0 nose · 1 left_eye_inner · 2 left_eye · 3 left_eye_outer · 4 right_eye_inner · 5 right_eye · 6 right_eye_outer · 7 left_ear · 8 right_ear · 9 mouth_left · 10 mouth_right · 11 left_shoulder · 12 right_shoulder · 13 left_elbow · 14 right_elbow · 15 left_wrist · 16 right_wrist · 17 left_pinky · 18 right_pinky · 19 left_index · 20 right_index · 21 left_thumb · 22 right_thumb · 23 left_hip · 24 right_hip · 25 left_knee · 26 right_knee · 27 left_ankle · 28 right_ankle · 29 left_heel · 30 right_heel · 31 left_foot_index · 32 right_foot_index`

`app/utils/landmarks.py` exposes `LANDMARK_NAMES: tuple[str, ...]` (index order) and `LANDMARK_INDEX: dict[str, int]`.

### 6.1.2 Mirroring and active sides

- `mirror("left_x") = "right_x"`, `mirror("right_x") = "left_x"`, names without prefix are unchanged.
- Exercises store the **left** triplet. Active sides: `laterality = left → [left]`, `right → [right]`, `bilateral → [left, right]`. The triplet for side `right` is `tuple(mirror(n) for n in stored_triplet)`.

### 6.1.3 Derivation of `required_landmarks` (server-side, stored in `exercises.required_landmarks`, recomputed on every exercise update; recomputed from the **effective** rules for `EffectiveTargets`)

```text
ANCHORS  = {left_shoulder, right_shoulder, left_hip, right_hip}      # always required (normalisation + trunk metrics)
required = ANCHORS
         ∪ ⋃_{side ∈ active_sides} ( primary_triplet(side) ∪ secondary_triplets(side) )
         ∪ ⋃_{rule ∈ enabled compensation rules} RULE_LANDMARKS[rule.code](active_sides)

RULE_LANDMARKS:
  trunk_lateral_lean, trunk_forward_lean : ANCHORS
  hip_drop                               : {left_hip, right_hip}
  shoulder_hike                          : {left_shoulder, right_shoulder}
  knee_valgus                            : ⋃_{side} {side_hip, side_knee, side_ankle}
  bilateral_asymmetry                    : primary triplets of both sides
```
The list is stored sorted by MediaPipe index.

## 6.2 Preprocessing (`app/services/preprocessing.py`) — Phase 3

### 6.2.1 Types

```python
@dataclass(frozen=True)
class PreprocessConfig:
    target_fs_hz: float; max_gap_ms: float; min_effective_fps: float; min_usable_frames: int
    quality_warning_ratio: float; max_low_confidence_ratio: float; min_visibility: float

@dataclass(frozen=True)
class QualityReport:                      # mirrors schemas.QualityReport
    n_input_frames: int; n_dropped_duplicate: int; n_dropped_out_of_order: int
    n_low_confidence_frames: int; low_confidence_ratio: float
    n_gaps: int; max_gap_ms: float; masked_ratio: float
    effective_fps: float; duration_ms: int; usable_frames: int; warnings: list[str]

@dataclass(frozen=True)
class PreparedSeries:
    t_ms: np.ndarray                      # (T,) uniform axis, t_ms[0] = 0, step = 1000 / target_fs_hz
    fs_hz: float
    landmarks: dict[str, np.ndarray]      # name -> (T, D) NORMALISED coordinates, NaN where masked; D = 2 or 3
    coordinate_space: Literal["2D", "3D"]
    scale: float                          # torso length L (pixels or metres)
    unit: Literal["px", "m"]
    quality: QualityReport

class DataQualityError(Exception):       # raised by preprocess(); session_service maps it to 422 INSUFFICIENT_DATA_QUALITY
    reason: str; quality: QualityReport | None
```

### 6.2.2 Steps (normative order)

| Step | Operation |
|---|---|
| **P1 Assemble** | Concatenate frames in `batch_seq` order into `ts (N,)`, `P[name] (N, D)`, `V[name] (N,)`; `D = 2` for `2D`, `3` for `3D`. |
| **P2 Order check** | Defensive re-check across batches: keep only strictly increasing `ts`; count removed frames in `n_dropped_duplicate` / `n_dropped_out_of_order`. |
| **P3 Time rebase** | `t_i = ts_i − ts_0` (ms). `duration_ms = t_{N−1}`. `effective_fps = (N − 1) / (duration_ms / 1000)`. Requires `N ≥ 2` and `duration_ms > 0`. |
| **P4 Units / aspect ratio** | `image_normalized`: `x_px = x · W`, `y_px = y · H`, `z_px = z · W` (MediaPipe's `z` shares the scale of `x`). Without this step angles are distorted whenever `W ≠ H`. `world_meters`: unchanged. |
| **P5 Visibility mask** | `valid_i = isfinite(P_i) ∧ V_i ≥ min_visibility`; invalid samples ← `NaN`. A frame is *low-confidence* iff any **required** landmark is invalid. `low_confidence_ratio = n_low_confidence_frames / N`. |
| **P6 Uniform resampling** | `t_u = arange(0, duration_ms, 1000 / target_fs_hz)`. For every landmark coordinate use only valid samples `(t_k, p_k)`: `p(t) = np.interp(t, t_k, p_k)`. A resampled sample is **masked (NaN)** if (a) `t < first valid t_k` or `t > last valid t_k`, or (b) the two valid neighbours around `t` are more than `max_gap_ms` apart and `t` does not coincide (±0.5 ms) with a valid sample. `n_gaps` = number of maximal masked runs plus accepted-frame gaps `> max_gap_ms`; `max_gap_ms` = largest such gap. |
| **P7 Normalisation** | Per frame origin `o(t) = (hip_L + hip_R) / 2`; **session-constant** scale `L = nanmedian_t ‖ (sh_L + sh_R)/2 − o(t) ‖` (torso length). `P_norm(t) = (P(t) − o(t)) / L`. Per-frame scale is forbidden (it injects noise). Angles are invariant to this transform; it makes amplitude features comparable across patients/cameras and is what is stored in the trace. Fail if `L` is NaN or `< 1e-6`. |
| **P8 Quality gate** | `usable_frames` = resampled samples where **all** required landmarks are finite. Raise `DataQualityError` if `effective_fps < min_effective_fps` (`FPS_TOO_LOW`), `usable_frames < min_usable_frames` (`TOO_FEW_USABLE_FRAMES`), `low_confidence_ratio > max_low_confidence_ratio` (`LOW_CONFIDENCE_RATIO_TOO_HIGH`) or scale invalid (`INVALID_TORSO_SCALE`). Warnings (non-fatal): `LOW_CONFIDENCE_HIGH` (`ratio > quality_warning_ratio`), `FPS_MISMATCH` (`\|effective − declared\| / declared > 0.30`), `TRACKING_GAPS` (`max_gap_ms > max_gap_ms config`). |

Reference implementation of P6 for one coordinate series:

```python
def resample_series(t_ms, values, valid, t_u, max_gap_ms):
    out = np.full(t_u.shape, np.nan)
    tv, vv = t_ms[valid], values[valid]
    if tv.size < 2:
        return out
    inside = (t_u >= tv[0]) & (t_u <= tv[-1])
    tu = t_u[inside]
    interp = np.interp(tu, tv, vv)
    idx = np.clip(np.searchsorted(tv, tu, side="left"), 1, tv.size - 1)
    left, right = tv[idx - 1], tv[idx]
    on_sample = np.minimum(np.abs(tu - left), np.abs(tu - right)) <= 0.5
    too_far = (right - left) > max_gap_ms
    interp[too_far & ~on_sample] = np.nan
    out[inside] = interp
    return out
```

## 6.3 Engine contract and constants (`app/services/biomechanics.py`)

```python
ANALYSIS_VERSION = "1.0.0"

@dataclass(frozen=True)
class AnalysisConfig:
    filter_method: Literal["savgol", "butterworth", "none"] = "savgol"
    sg_window_samples: int = 9;  sg_polyorder: int = 3
    butter_order: int = 2;       butter_cutoff_hz: float = 6.0
    min_peak_distance_ms: int = 500
    detection_prominence_fraction: float = 0.30
    detection_min_prominence_deg: float = 10.0
    rep_onset_fraction: float = 0.10
    set_gap_ms: int = 4000
    baseline_window_ms: int = 1500;  baseline_min_samples: int = 5
    deviation_merge_gap_ms: int = 200
    tracking_loss_masked_fraction: float = 0.20
    rom_severity_low: float = 0.85;  rom_severity_medium: float = 0.60
    cadence_fast_low: float = 0.75;  cadence_fast_medium: float = 0.50
    cadence_slow_medium: float = 1.25; cadence_slow_high: float = 1.75
    weight_valid_reps_bilateral: float = 0.50; weight_rom_bilateral: float = 0.30; weight_symmetry_bilateral: float = 0.20
    weight_valid_reps_unilateral: float = 0.60; weight_rom_unilateral: float = 0.40
    penalty_weights: tuple[float, float, float] = (1.0, 3.0, 6.0)      # low, medium, high
    penalty_scale: float = 5.0;  penalty_cap: float = 25.0
    band_excellent: float = 85.0; band_good: float = 70.0; band_fair: float = 50.0

@dataclass(frozen=True)
class RepResult: ...        # fields = columns of session_repetitions (§4.4.9) minus id/session_id/created_at
@dataclass(frozen=True)
class DeviationResult: ...  # fields = columns of session_deviations (§4.4.10) minus id/session_id/created_at
@dataclass(frozen=True)
class AnalysisResult:
    summary: dict            # keys = the summary columns of §4.4.7 (see §6.9.1)
    repetitions: list[RepResult]
    deviations: list[DeviationResult]
    traces: dict[str, np.ndarray]   # §6.9.4
    warnings: list[str]
    analysis_version: str

def analyze(series: PreparedSeries, targets: EffectiveTargets, cfg: AnalysisConfig) -> AnalysisResult: ...
```

`AnalysisConfig` defaults MUST be overridable from `Settings` (`FILTER_METHOD`, `SG_*`, `BUTTER_*`, `MIN_PEAK_DISTANCE_MS`, `SET_GAP_MS`, `REP_ONSET_FRACTION`, `DEVIATION_MERGE_GAP_MS`) via `AnalysisConfig.from_settings(settings)`; the engine itself never imports settings.

Derived target values (from `EffectiveTargets`): `target_peak = max_angle if peak_direction == "increase" else min_angle`; `rest_angle = the other bound`; `target_rom = max_angle − min_angle`; target window `W = [target_peak − tolerance, target_peak + tolerance]`.

## 6.4 Signal filtering and smoothing (B1)

Smoothing is applied to **every coordinate series of every required landmark** (so that angles, velocities and posture metrics all derive from smoothed data). `NaN` samples are never filtered across: the series is split into maximal runs of finite samples and each run is filtered independently.

**Savitzky–Golay** (default). For window `w = 2m + 1` samples and polynomial order `p`, the smoothed value at sample `i` is the value of the least-squares polynomial of degree `p` fitted over the window centred at `i`:

```text
y_i = Σ_{j=-m..m} c_j · x_{i+j},        c = e_0ᵀ (AᵀA)⁻¹ Aᵀ,     A_{j,k} = jᵏ  (j = -m..m, k = 0..p)
first derivative (used for angular velocity):  c' = e_1ᵀ (AᵀA)⁻¹ Aᵀ / Δt     (scipy: savgol_filter(..., deriv=1, delta=Δt))
```
Defaults: `w = 9` samples (300 ms @ 30 Hz), `p = 3`. Call `scipy.signal.savgol_filter(run, w, p, mode="interp")`.

**Butterworth low-pass** (`FILTER_METHOD=butterworth`): magnitude response `|H(jω)|² = 1 / (1 + (ω/ω_c)^{2n})`; implemented as `sos = butter(N=2, Wn=fc/(fs/2), btype="low", output="sos")` and zero-phase `sosfiltfilt(sos, run)` with `fc = 6 Hz`.

**Safe fallback for short runs** (`n` = length of the finite run):

| Condition | Action |
|---|---|
| Savitzky–Golay, `n ≥ w` | normal |
| Savitzky–Golay, `3 ≤ n < w` | `w' = largest odd ≤ n`, `p' = min(p, w' − 1)` |
| Savitzky–Golay, `n < 3` | leave raw; add warning `SIGNAL_TOO_SHORT_FOR_FILTER` (once) |
| Butterworth, `n > 3·(2·order + 1)` (= `sosfiltfilt` default `padlen`) | normal |
| Butterworth, shorter | fall back to Savitzky–Golay rules above |
| `none` | identity |

**Angular velocity:** with `method=savgol`, `ω = savgol_filter(θ_run, w, p, deriv=1, delta=1/fs)` per finite run (deg/s). With `butterworth`, `ω = np.gradient(θ_filtered, 1/fs)` per run.

## 6.5 Joint angles, kinematics, ROM and symmetry (B2–B3)

### 6.5.1 Joint angle from a landmark triplet

For proximal point **A**, vertex **B**, distal point **C** (normalised, smoothed coordinates), `u = A − B`, `v = C − B`:

```text
2D :  cross = |u_x·v_y − u_y·v_x|
3D :  cross = ‖u × v‖
θ   = degrees( atan2(cross, u · v) )          ∈ [0°, 180°]     (numerically stable at 0° and 180°)
θ   = NaN  if ‖u‖ < 1e-6 or ‖v‖ < 1e-6 or any input is NaN
```
(`atan2` form is mathematically equal to `arccos(u·v / (‖u‖‖v‖))`.) In `2D` sessions only `x, y` are used; in `3D` sessions `x, y, z`.

```python
def joint_angle_deg(a, b, c):                      # (T, D) arrays -> (T,)
    u, v = a - b, c - b
    cross = np.abs(u[:, 0]*v[:, 1] - u[:, 1]*v[:, 0]) if u.shape[1] == 2 else np.linalg.norm(np.cross(u, v), axis=1)
    ang = np.degrees(np.arctan2(cross, np.einsum("ij,ij->i", u, v)))
    ang[(np.linalg.norm(u, axis=1) < 1e-6) | (np.linalg.norm(v, axis=1) < 1e-6)] = np.nan
    return ang
```

Worked example (shoulder abduction): vertex = `left_shoulder`, A = `left_hip`, C = `left_elbow` ⇒ arm hanging down ≈ 0–15°, arm horizontal ≈ 90°, arm overhead ≈ 170°.

### 6.5.2 Primary signal, kinematics, ROM

- For each active side `s` compute `θ_s(t)`. **Primary signal** `θ(t)`: unilateral ⇒ `θ_s`; bilateral ⇒ `nanmean(θ_L, θ_R)` (if one side is NaN use the other; both NaN ⇒ NaN).
- Angular velocity `ω(t)` of `θ(t)` (§6.4).
- **Session ROM:** `rom_min = nanmin θ`, `rom_max = nanmax θ`, `rom_p2p = rom_max − rom_min`.
- **Rep ROM:** `rom_deg = nanmax θ[start:end] − nanmin θ[start:end]`.
- Secondary angles are computed per active side the same way; per rep store `{name: {min, max}}` of the side-mean signal (informational, not scored).

### 6.5.3 Bilateral symmetry

For bilateral exercises, per rep with `ROM_L`, `ROM_R` (peak-to-peak of `θ_L`, `θ_R` inside the rep):

```text
asymmetry_pct_rep = |ROM_L − ROM_R| / ( (ROM_L + ROM_R) / 2 ) · 100          (undefined if mean < 1° ⇒ symmetry_score = None)
symmetry_score_rep = clip(100 − asymmetry_pct_rep, 0, 100)                   (100 = perfect symmetry)
session symmetry_index = mean(symmetry_score_rep over reps where defined)    (None for unilateral exercises)
```
Frame-wise left–right difference (for the compensation rule `bilateral_asymmetry`): `Δθ(t) = |θ_L(t) − θ_R(t)|`.

## 6.6 Posture deviation and compensation detection (B6)

Time-series rules are evaluated **only inside repetition windows** `[start_ms, end_ms]` (never during rest), so every deviation carries a `rep_index`.

### 6.6.1 Metrics

Let `mid_sh(t) = (sh_L + sh_R)/2`, `mid_hip(t) = (hip_L + hip_R)/2`, `τ(t) = mid_sh − mid_hip`, `h(t) = hip_R − hip_L`, `q(t) = sh_R − sh_L` (all normalised, smoothed).

| Rule `code` | Signed series `s(t)` (degrees) | Deviation metric `m(t)` | Baseline | Joint / side recorded | Notes |
|---|---|---|---|---|---|
| `trunk_lateral_lean` | `atan2(τ_x, \|τ_y\|)` | `\|s − b\|` | yes | `trunk` / `both` | frontal-plane lean from vertical |
| `trunk_forward_lean` | `atan2(τ_z, \|τ_y\|)` | `\|s − b\|` | yes | `trunk` / `both` | **3D sessions only**; in `2D` the rule is skipped and warning `RULE_SKIPPED_2D:trunk_forward_lean` added |
| `hip_drop` | `atan2(h_y, \|h_x\|)` | `\|s − b\|` | yes | `pelvis` / `both` | pelvic obliquity |
| `shoulder_hike` | `atan2(q_y, \|q_x\|)` | `\|s − b\|` | yes | `shoulders` / `both` | shoulder-line tilt (hiking/shrugging) |
| `knee_valgus` | see below | `m_side(t)` | no | `left_knee` / `right_knee`, side `left`/`right` | evaluated per active side; best with `frontal` camera view |
| `bilateral_asymmetry` | — | `Δθ(t) = \|θ_L − θ_R\|` | no | primary vertex name without side (e.g. `shoulder`, `knee`) / `both` | bilateral exercises only |

**Knee valgus (per side, 2D projection on x–y):** `u = hip − knee`, `v = ankle − knee`; `interior = degrees(atan2(|u_x v_y − u_y v_x|, u·v))`; `fppa_dev = 180° − interior` (frontal-plane projection angle deviation). *Medial test:* `line_x = hip_x + (ankle_x − hip_x)·(knee_y − hip_y)/(ankle_y − hip_y)` (NaN if `|ankle_y − hip_y| < 1e-6`); `disp = knee_x − line_x`; `medial_dir = sign(mid_hip_x − hip_x)`; the knee is *medial* iff `disp · medial_dir > 0`. `m_side(t) = fppa_dev if medial else 0`.

**Baseline `b`** (rules with *yes*): median of `s(t)` over `t ∈ [0, min(first_rep_start_ms, 1500 ms)]` using finite samples; if fewer than `baseline_min_samples` (5) finite samples ⇒ `b = 0`. This removes the effect of a slightly rotated/tilted camera or habitual posture. If no repetitions were detected no deviation is evaluated.

A rule is **skipped** (with warning `RULE_SKIPPED_MISSING_LANDMARKS:<code>`) if its landmarks are NaN for the entire session, or (`RULE_SKIPPED_2D:<code>`) if it needs 3D and the session is 2D. Disabled rules (`enabled=false`) are ignored silently.

### 6.6.2 Run detection (per rule, per rep window, per side where applicable)

```text
1. mask(t)  = finite(m(t)) ∧ m(t) > threshold_deg                         for t in rep window
2. runs     = maximal consecutive True segments of mask
3. merge    : two runs separated by ≤ DEVIATION_MERGE_GAP_MS (200 ms) become one
4. filter   : keep a run only if (t_end − t_start + 1000/fs) ≥ rule.min_duration_ms     (default 300 ms)
5. for each kept run:  measured = nanmax(m over run);  ratio = measured / threshold_deg
6. severity = low    if ratio ≤ rule.medium_factor              (default 1.25)
              medium if ratio ≤ rule.high_factor                (default 1.75)
              high   otherwise
7. emit DeviationResult(type=rule.code, severity, joint, side, start_ms, end_ms, measured_value=measured,
                        expected_value=threshold_deg, unit="deg", rep_index, description)
```

Worked example (`trunk_lateral_lean`, threshold 12°): measured 14° ⇒ ratio 1.17 ⇒ `low`; 18° ⇒ 1.5 ⇒ `medium`; 25° ⇒ 2.08 ⇒ `high`.

## 6.7 Repetition segmentation and validation (B4, B5, B7)

### 6.7.1 Signal orientation and fill

`x(t) = θ(t)` if `peak_direction == "increase"` else `−θ(t)` (so a repetition is always a **peak** of `x`). For detection only, NaN gaps in `x` are filled by linear interpolation (edges: nearest finite value) giving `x_f`; the original NaN mask is kept for `masked_fraction`.

### 6.7.2 Peak detection (`scipy.signal.find_peaks`)

```python
prominence = max(cfg.detection_min_prominence_deg, cfg.detection_prominence_fraction * target_rom)   # default max(10°, 0.30·ROM)
distance   = max(3, round(cfg.min_peak_distance_ms / 1000 * fs))                                      # default 15 samples @ 30 Hz
peaks, props = find_peaks(x_f, prominence=prominence, distance=distance)
```
Detection is deliberately **permissive** (physical minimum spacing 0.5 s, not the prescribed `min_rep_duration_ms`) so that rushed or incomplete repetitions are **detected and flagged** instead of silently disappearing. Validity against the prescription is decided afterwards (§6.7.5). If a patient moves less than the prominence, no repetition is detected ⇒ warning `NO_REPETITIONS_DETECTED` (the doctor should lower the plan targets).

### 6.7.3 Boundaries (onset / offset)

For peak `p_i` (index `i`), with `x_peak = x_f[p_i]`:

```text
start-base region : (p_{i-1}, p_i)  or [0, p_i]  for the first rep;     x_base_s = min(x_f over region)
end-base region   : (p_i, p_{i+1})  or [p_i, T-1] for the last rep;     x_base_e = min(x_f over region)

thr_s = x_base_s + REP_ONSET_FRACTION · (x_peak − x_base_s)               (REP_ONSET_FRACTION = 0.10)
thr_e = x_base_e + REP_ONSET_FRACTION · (x_peak − x_base_e)

start = last index  j ≤ p_i, scanning backwards from p_i, with x_f[j] ≤ thr_s
end   = first index j ≥ p_i, scanning forwards  from p_i, with x_f[j] ≤ thr_e
```
If the scan reaches the data edge without crossing the threshold, `start = 0` / `end = T − 1` and the rep is flagged **incomplete** (`INCOMPLETE_REP`; warnings `INCOMPLETE_FIRST_REP` / `INCOMPLETE_LAST_REP`). Times: `start_ms = round(t_u[start])`, `peak_ms`, `end_ms` likewise.

### 6.7.4 Per-repetition metrics

`rep_index` (1-based, chronological); `duration_ms = end_ms − start_ms`; `start_angle/peak_angle/end_angle = θ[start]/θ[p]/θ[end]`; `rom_deg` (§6.5.2); `max/mean |ω|` inside `[start, end]`; `masked_fraction` = share of NaN samples of the primary signal in `[start, end]`; `symmetry_score` (§6.5.3); `secondary_metrics`; **signed peak error**

```text
peak_error_deg = (peak_angle − target_peak)   if peak_direction == "increase"
               = (target_peak − peak_angle)   if peak_direction == "decrease"
# positive ⇒ the patient went FURTHER than the target in the movement direction; negative ⇒ fell short.
```

**Set grouping:** `set_index = 1`; a new set starts when `start_ms(rep_k) − end_ms(rep_{k−1}) > SET_GAP_MS` (4000 ms).

### 6.7.5 Validity rules (all evaluated, reasons collected in this order)

| Reason | Condition |
|---|---|
| `INCOMPLETE_REP` | onset or offset not found inside the recording (§6.7.3) |
| `TRACKING_LOSS` | `masked_fraction > 0.20` |
| `ROM_INSUFFICIENT` | `peak_error_deg < −tolerance` (peak does not reach the window) |
| `ROM_EXCEEDED` | `peak_error_deg > +tolerance` **and** `allow_overshoot == false` |
| `TOO_FAST` | `duration_ms < min_rep_duration_ms` (not evaluated for incomplete reps) |
| `TOO_SLOW` | `duration_ms > max_rep_duration_ms` (not evaluated for incomplete reps) |
| `COMPENSATION_HIGH` | at least one deviation of a `COMPENSATION_TYPES` type with severity `high` and `rep_index == this rep` |

`is_valid = (reasons == [])`.

### 6.7.6 Rep-level deviations (B7)

Emitted for every rep (interval `[start_ms, end_ms]`, unit as shown). `joint` = primary vertex name without side prefix (e.g. `shoulder`, `knee`), `side` = `both` for bilateral else the active side.

| Type | Emitted when | `measured_value` / `expected_value` | Severity |
|---|---|---|---|
| `insufficient_rom` | `peak_error_deg < −tolerance` | `peak_angle` / nearest window edge (`target_peak − tolerance` for increase, `target_peak + tolerance` for decrease) [deg] | `achieved = rom_deg / target_rom`: `≥ 0.85` low, `≥ 0.60` medium, else high |
| `rom_exceeded` | `peak_error_deg > +tolerance` | `peak_angle` / exceeded window edge [deg] | `low` if `allow_overshoot` else `medium` |
| `rushed_cadence` | `duration_ms < min_rep_duration_ms` and not incomplete | `duration_ms` / `min_rep_duration_ms` [ms] | `r = duration/min`: `≥ 0.75` low, `≥ 0.50` medium, else high |
| `slow_cadence` | `duration_ms > max_rep_duration_ms` and not incomplete | `duration_ms` / `max_rep_duration_ms` [ms] | `r = duration/max`: `≤ 1.25` low, `≤ 1.75` medium, else high |

### 6.7.7 Human-readable descriptions (templates; `{t0}`/`{t1}` in seconds with 1 decimal, values 1 decimal)

| Type | Template |
|---|---|
| `trunk_lateral_lean` | `Trunk lateral lean of {m}° (limit {thr}°) during repetition {r} between {t0} s and {t1} s.` |
| `trunk_forward_lean` | `Excessive forward trunk lean of {m}° (limit {thr}°) during repetition {r} between {t0} s and {t1} s.` |
| `hip_drop` | `Pelvic drop of {m}° (limit {thr}°) during repetition {r} between {t0} s and {t1} s.` |
| `shoulder_hike` | `Shoulder elevation (hiking) of {m}° (limit {thr}°) during repetition {r} between {t0} s and {t1} s.` |
| `knee_valgus` | `Knee valgus (inward collapse) of {m}° at the {side} knee (limit {thr}°) during repetition {r} between {t0} s and {t1} s.` |
| `bilateral_asymmetry` | `Left–right difference of {m}° in the {joint} angle (limit {thr}°) during repetition {r} between {t0} s and {t1} s.` |
| `insufficient_rom` | `Peak {joint} angle {peak}° did not reach the target window {lo}°–{hi}° in repetition {r} ({pct}% of the target range of motion).` |
| `rom_exceeded` | `Peak {joint} angle {peak}° exceeded the target window {lo}°–{hi}° in repetition {r}.` |
| `rushed_cadence` | `Repetition {r} lasted {d} s, shorter than the minimum {min} s (movement too fast).` |
| `slow_cadence` | `Repetition {r} lasted {d} s, longer than the maximum {max} s (movement too slow).` |

## 6.8 Composite session score (B8)

Let `N_det` = detected reps, `N_pres = target_sets × target_reps`, `V` = valid reps.

```text
R  (valid-repetition score) = 100 · V / max(N_det, N_pres)                       # penalises invalid AND missing reps
e_i = peak_error_deg of rep i
shortfall_i = max(0, −e_i − tolerance)
overshoot_i = max(0,  e_i − tolerance)
loss_i      = shortfall_i                      if allow_overshoot
            = shortfall_i + overshoot_i        otherwise
rom_acc_i   = clip(1 − loss_i / (0.5 · target_rom), 0, 1)
M  (ROM-accuracy score)     = 100 · mean_i(rom_acc_i)
S  (symmetry score)         = session symmetry_index                           # bilateral only; None otherwise
W_sev = {low: 1, medium: 3, high: 6}
load  = Σ_{d ∈ deviations with type ∈ COMPENSATION_TYPES} W_sev[d.severity] / max(1, N_det)
P  (posture penalty)        = min(25, 5 · load)

bilateral  : raw = 0.50·R + 0.30·M + 0.20·S
unilateral : raw = 0.60·R + 0.40·M
score_overall = round( clip(raw − P, 0, 100), 1 )
band : ≥ 85 "excellent" · ≥ 70 "good" · ≥ 50 "fair" · else "poor"
```

- Rep-level deviations (ROM, cadence) are **not** counted in `P` (they already reduce `R` and `M`).
- If `S` is `None` for a bilateral exercise (all reps undefined) use the unilateral weights.
- `N_det = 0` ⇒ `R = M = 0`, `S = None`, `P = 0`, `score_overall = 0`, band `poor`, warning `NO_REPETITIONS_DETECTED`; the session still ends `completed`.
- Worked example (bilateral, `N_det = N_pres = 10`, `V = 8`, `M = 94.1`, `S = 93.5`, `Σ W_sev = 18`): `R = 80`, `raw = 40 + 28.23 + 18.7 = 86.93`, `load = 1.8`, `P = 9.0` ⇒ `score_overall = 77.9` (`good`).
- Extra reps beyond `N_pres` are kept and listed; add warning `EXTRA_REPS_BEYOND_PRESCRIPTION` when `N_det > N_pres`.

## 6.9 Outputs

### 6.9.1 Mapping `AnalysisResult.summary` → `exercise_sessions` columns

| Column | Definition |
|---|---|
| `total_reps` / `valid_reps` / `invalid_reps` | `N_det` / `V` / `N_det − V` |
| `expected_reps` | `N_pres` |
| `completion_ratio` | `min(1, N_det / N_pres)` |
| `valid_rep_ratio` | `V / N_det` (0 if `N_det = 0`) |
| `rom_min_deg`, `rom_max_deg`, `rom_p2p_deg` | §6.5.2 (session level) |
| `mean_peak_angle_deg`, `mean_rep_rom_deg` | mean over reps of `peak_angle`, `rom_deg` |
| `target_rom_deg` | `max_angle − min_angle` |
| `mean_rep_duration_ms` | mean `duration_ms` |
| `mean_peak_angular_velocity_deg_s` | mean over reps of `max \|ω\|` |
| `symmetry_index` | §6.5.3 |
| `score_*`, `posture_penalty`, `score_band` | §6.8 (`score_valid_reps = R`, `score_rom = M`, `score_symmetry = S`) |
| `deviation_count_low/medium/high` | counts over **all** deviations by severity |
| `has_high_severity` | any deviation with severity `high` |

### 6.9.2 Warning codes

`NO_REPETITIONS_DETECTED`, `EXTRA_REPS_BEYOND_PRESCRIPTION`, `INCOMPLETE_FIRST_REP`, `INCOMPLETE_LAST_REP`, `SIGNAL_TOO_SHORT_FOR_FILTER`, `RULE_SKIPPED_2D:<code>`, `RULE_SKIPPED_MISSING_LANDMARKS:<code>`, plus the preprocessing warnings `LOW_CONFIDENCE_HIGH`, `FPS_MISMATCH`, `TRACKING_GAPS`.

### 6.9.3 Determinism and performance

No randomness, no wall-clock, no global state: identical input ⇒ identical output. Internal float64; round only on output (angles 2 decimals, scores 1 decimal). A 3 000-frame (100 s @ 30 Hz) session MUST be analysed in < 1 s on a laptop. `analysis_version` is stored with every session.

### 6.9.4 Trace artefact (`.npz`, `np.savez_compressed`, float32 unless noted)

| Array | Shape | Unit | Exposed by `GET /sessions/{id}/trace` |
|---|---|---|---|
| `t_ms` | (T,) | ms | always (`t_ms` field) |
| `angle_primary` | (T,) | deg | series `angle_primary` |
| `angle_left`, `angle_right` | (T,) | deg | series (bilateral only) |
| `angular_velocity` | (T,) | deg/s | series |
| `asymmetry_deg` | (T,) | deg | series (bilateral only) |
| `metric_trunk_lateral_lean`, `metric_trunk_forward_lean`, `metric_hip_drop`, `metric_shoulder_hike`, `metric_knee_valgus_left`, `metric_knee_valgus_right` | (T,) | deg | series (only for evaluated rules; baseline-corrected `m(t)`) |
| `rep_index_at_t` | (T,) int16 | — | series (0 outside reps) |
| `masked` | (T,) bool | — | series (1 where the primary signal is NaN) |
| `lm__<landmark_name>` | (T, D) | normalised | **never** exposed through the API (storage only) |

`TraceStore.save` stores metadata (`fs_hz`, `analysis_version`, `array names`) alongside; `session_traces.arrays` lists the names.

## 6.10 Function inventory (all pure, all unit-tested)

```python
# preprocessing.py
def preprocess(frames: Sequence[FrameData], meta: SessionMeta, required: Sequence[str], cfg: PreprocessConfig) -> PreparedSeries
def resample_series(t_ms, values, valid, t_u, max_gap_ms) -> np.ndarray
def normalise_landmarks(landmarks: dict[str, np.ndarray], coordinate_space) -> tuple[dict[str, np.ndarray], float]

# biomechanics.py
def smooth_series(x: np.ndarray, fs: float, cfg: AnalysisConfig) -> tuple[np.ndarray, list[str]]
def smooth_landmarks(series: PreparedSeries, cfg: AnalysisConfig) -> tuple[dict[str, np.ndarray], list[str]]
def finite_runs(x: np.ndarray) -> list[tuple[int, int]]                       # [lo, hi) of finite runs
def joint_angle_deg(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray
def angular_velocity(theta: np.ndarray, fs: float, cfg: AnalysisConfig) -> np.ndarray
def compute_angles(lm, targets, coordinate_space) -> dict[str, np.ndarray]    # theta_left/right/primary + secondary
def segment_repetitions(theta: np.ndarray, fs: float, targets, cfg) -> list[RepCandidate]
def group_sets(reps: list[RepCandidate], cfg) -> list[RepCandidate]
def evaluate_repetitions(candidates, theta, omega, angles, targets, cfg) -> list[RepResult]
def compute_compensation_metrics(lm, angles, targets, coordinate_space) -> dict[str, np.ndarray]
def detect_time_series_deviations(metrics, reps, targets, cfg, fs) -> tuple[list[DeviationResult], list[str]]
def detect_rep_level_deviations(reps, targets, cfg) -> list[DeviationResult]
def apply_compensation_invalidation(reps, deviations) -> list[RepResult]
def compute_scores(reps, deviations, targets, cfg) -> ScoreResult
def analyze(series, targets, cfg) -> AnalysisResult
```

## 6.11 Reference exercise catalog (seed data, `app/db/seed.py`)

### 6.11.1 `shoulder_abduction`

```json
{
  "code": "shoulder_abduction", "name": "Shoulder Abduction",
  "description": "Raise both arms sideways away from the body to the target height, then lower slowly under control.",
  "body_region": "shoulder", "target_joints": ["shoulder"], "laterality": "bilateral",
  "recommended_camera_view": "frontal",
  "primary_angle": {"name": "shoulder_abduction", "landmarks": ["left_hip", "left_shoulder", "left_elbow"], "requires_3d": false},
  "secondary_angles": [{"name": "elbow_extension", "landmarks": ["left_shoulder", "left_elbow", "left_wrist"]}],
  "peak_direction": "increase", "min_angle": 20, "max_angle": 150, "tolerance": 10,
  "target_sets": 3, "target_reps": 10,
  "target_rep_duration_ms": 3500, "min_rep_duration_ms": 2500, "max_rep_duration_ms": 4500,
  "allow_overshoot": true,
  "compensation_rules": [
    {"code": "trunk_lateral_lean",  "threshold_deg": 12, "min_duration_ms": 300},
    {"code": "shoulder_hike",       "threshold_deg": 8,  "min_duration_ms": 300},
    {"code": "bilateral_asymmetry", "threshold_deg": 15, "min_duration_ms": 300}
  ]
}
```

### 6.11.2 `knee_flexion_squat`

```json
{
  "code": "knee_flexion_squat", "name": "Bodyweight Squat (Knee Flexion)",
  "description": "Bend the knees to the target depth keeping knees aligned over the feet and the trunk upright, then rise.",
  "body_region": "knee", "target_joints": ["knee", "hip"], "laterality": "bilateral",
  "recommended_camera_view": "frontal",
  "primary_angle": {"name": "knee_flexion", "landmarks": ["left_hip", "left_knee", "left_ankle"], "requires_3d": false},
  "secondary_angles": [],
  "peak_direction": "decrease", "min_angle": 90, "max_angle": 170, "tolerance": 10,
  "target_sets": 3, "target_reps": 10,
  "target_rep_duration_ms": 3000, "min_rep_duration_ms": 2000, "max_rep_duration_ms": 4500,
  "allow_overshoot": true,
  "compensation_rules": [
    {"code": "knee_valgus",          "threshold_deg": 10, "min_duration_ms": 300},
    {"code": "hip_drop",             "threshold_deg": 6,  "min_duration_ms": 300},
    {"code": "trunk_lateral_lean",   "threshold_deg": 10, "min_duration_ms": 300},
    {"code": "trunk_forward_lean",   "threshold_deg": 35, "min_duration_ms": 400},
    {"code": "bilateral_asymmetry",  "threshold_deg": 12, "min_duration_ms": 300}
  ]
}
```

### 6.11.3 Additional seeds (same JSON shape)

| Field | `elbow_flexion` | `hip_abduction_standing` |
|---|---|---|
| `name` / `body_region` | Elbow Flexion / `elbow` | Standing Hip Abduction / `hip` |
| `laterality` | `right` (stored triplet is left-side, mirrored at runtime) | `left` |
| `primary_angle.landmarks` | `left_shoulder, left_elbow, left_wrist` | `left_shoulder, left_hip, left_knee` |
| `peak_direction` | `decrease` | `decrease` |
| `min_angle` / `max_angle` / `tolerance` | 40 / 165 / 10 | 145 / 178 / 5 |
| sets × reps | 3 × 12 | 3 × 10 |
| `target / min / max_rep_duration_ms` | 3000 / 2000 / 4500 | 3000 / 2000 / 4500 |
| `recommended_camera_view` | `frontal` | `frontal` |
| `compensation_rules` | `trunk_lateral_lean` 10°, `shoulder_hike` 8° | `trunk_lateral_lean` 8°, `hip_drop` 5° |

---
# 7. Step-by-Step Implementation Plan for Kiro CLI (Phases 1 to 6)

## 7.0 Working agreement for the agent

**Loop for every phase** (do not skip steps):

1. Read the phase below **and** the sections it references (§4 tables, §5 endpoints, §6 engine).
2. Implement the tasks in the listed order. Keep routers thin (§1.5).
3. Create the phase's Alembic migration: `alembic revision --autogenerate -m "phaseN_<topic>"`, rename the file to `000N_phaseN_<topic>.py`, **review the generated SQL** (enums as VARCHAR + CHECK, FKs, indexes, unique constraints from §4), then `alembic upgrade head`.
4. Write the tests listed for the phase (tests are part of the deliverable, not optional).
5. Run, in this order: `ruff check .` → `pytest tests/phaseN -v` → `pytest -q` (all previous phases must stay green).
6. Tick every *Definition of Done* item. Only then `git commit -m "phase(N): <summary>"` and continue.

**Cross-phase stubs (intentional):** `app/services/notification_service.py` is created in Phase 1 as a **no-op stub** with its final signature (`async def notify(...) -> None`, `async def dispatch(...) -> None`). Services call it from the moment their events exist (verify/assign in Phase 1, plan events in Phase 2, session completion in Phase 4). Phase 6 replaces the stub with the real implementation (table, REST, WebSocket) without touching callers.

### 7.0.1 Test infrastructure (create in Phase 1, extend later)

`pytest.ini`:

```ini
[pytest]
asyncio_mode = auto
asyncio_default_fixture_loop_scope = function
testpaths = tests
addopts = -q
markers =
    slow: performance/large-data tests (deselect with -m "not slow")
filterwarnings =
    ignore::DeprecationWarning:passlib.*
```

`tests/conftest.py` MUST provide:

| Fixture / helper | Behaviour |
|---|---|
| `settings` (autouse) | Test `Settings`: `ENVIRONMENT=test`, strong dummy `SECRET_KEY`, `BCRYPT_ROUNDS=4`, `TRACE_STORAGE_DIR=tmp_path`. |
| `engine` / `db` | `create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})`, `PRAGMA foreign_keys=ON`, `Base.metadata.create_all` per test function. |
| `client` | `httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")` with `app.dependency_overrides[get_db]` bound to the test session factory. |
| `make_user(role, *, verified=True, email=None)` | Inserts a user directly; returns `(user, password)`. |
| `auth_headers(user_or_email)` | Logs in through the API and returns `{"Authorization": "Bearer …"}`. |
| `assign(doctor, patient)` | Inserts an active assignment. |
| `make_exercise(**overrides)` / `make_plan(patient, doctor, exercises=[…])` | Factories in `tests/factories.py` using the §6.11 seed JSON as defaults. |
| WebSocket tests | Use the **synchronous** `starlette.testclient.TestClient` as a context manager for REST **and** WebSocket in the same test, with a **file-based** temporary SQLite database (`tmp_path`), to avoid sharing an async engine across event loops. |

### 7.0.2 Synthetic motion generator (`app/utils/synthetic.py`, created in Phase 3, reused by tests and `scripts/simulate_session.py`)

```python
def generate_session_frames(
    exercise: str | EffectiveTargets,        # "shoulder_abduction", "knee_flexion_squat", ... or explicit targets
    *, n_reps: int = 10, n_sets: int = 1,
    rep_duration_s: float = 3.5, rest_gap_s: float = 0.6, set_gap_s: float = 6.0,
    lead_in_s: float = 1.5, tail_s: float = 1.0,
    rest_deg: float | None = None, peak_deg: float | None = None,   # default: exercise rest/target peak
    fps: float = 30.0, jitter_ms: float = 0.0,
    noise_std: float = 0.002, seed: int = 0,                        # noise in normalised image units
    video_size: tuple[int, int] = (1280, 720),
    coordinate_space: Literal["2D", "3D"] = "2D",
    trunk_lean_deg: float = 0.0, lean_reps: Collection[int] = (),   # lateral lean applied to the listed 1-based reps
    right_peak_deg: float | None = None,                            # makes the right side differ (asymmetry)
    low_visibility_windows_ms: Sequence[tuple[float, float]] = (),  # visibility = 0.1 in these windows
    dropped_windows_ms: Sequence[tuple[float, float]] = (),         # frames removed (tracking gaps)
    start_timestamp_ms: float = 10_000.0,
) -> SyntheticSession      # .frames: list[dict]  (API-ready), .truth: dict (peaks_ms, rep_windows_ms, theta(t) per side)
```

Contract:
- Per repetition the true primary angle follows `θ(τ) = rest + (peak − rest) · (1 − cos(2πτ/T)) / 2`, `τ ∈ [0, T]`, `T = rep_duration_s`; rests of `rest_gap_s` between reps, `set_gap_s` between sets, `lead_in_s` before, `tail_s` after (angle = `rest`).
- Geometry is built in **pixel space** (so aspect ratio is exercised) and divided by `(W, H)` to produce normalised `x, y`. Reference construction for `shoulder_abduction` (image convention, `y` down): shoulders at `(0.57, 0.30)` and `(0.43, 0.30)`, hips **directly below** the shoulders at `y = 0.62`, upper-arm length `0.16` (relative to image height), `elbow = shoulder + L·(±sin θ, cos θ)` (`+` for the left arm), wrist continues the arm (straight). Hence the true angle at `left_shoulder` between `left_hip` and `left_elbow` is exactly `θ`. Other exercises use an analogous planar two-link construction where `θ` is the interior angle at the vertex of the stored triplet; trunk, pelvis and shoulder lines stay level/vertical unless a perturbation is requested.
- Gaussian noise `N(0, noise_std²)` on every coordinate with `np.random.default_rng(seed)`; visibility 0.99 unless in a low-visibility window.
- `trunk_lean_deg` rotates both shoulders around the mid-hip point in the frontal plane with a raised-cosine ramp over the rep, so the true lateral lean peaks at `trunk_lean_deg`.
- Determinism: same arguments ⇒ identical output.

---

## Phase 1 — API Foundation, Authentication & Role Management

**Goal:** a running FastAPI service with environment configuration, database connectivity, modular `/api/v1` routing, JWT authentication with refresh rotation, and strict RBAC for `patient`, `doctor`, `admin`, including doctor–patient assignments.

**References:** §1.3, §1.5, §1.7, §2, §3, §4.4.1–4.4.3, §5.0.1, §5.0.3, §5.1, §5.2, §5.7.

### Tasks

| # | Task | Files |
|---|---|---|
| 1.1 | Scaffold the repository exactly as §3.1 (empty packages with docstrings), `requirements.txt`, `requirements-dev.txt`, `pytest.ini` (§7.0.1), `.gitignore` (`.venv/`, `.env`, `*.db`, `data/`, `__pycache__/`), `.env.example` (§8.2), `docs/DECISIONS.md`, `ruff.toml` (`line-length = 100`). | repo root |
| 1.2 | Settings with every variable of §2.4 plus `BCRYPT_ROUNDS` (default 12); `get_settings()` cached; refuse to boot in `production` when `SECRET_KEY` is shorter than 32 chars or starts with `change-me`. | `app/core/config.py` |
| 1.3 | Database layer: `Base` with naming convention, `UTCDateTime`, `JSONType`, mixins; async engine/sessionmaker (`expire_on_commit=False`); SQLite `PRAGMA foreign_keys=ON` listener; `get_db`. | `app/db/base.py`, `app/db/session.py` |
| 1.4 | Enums and models `User`, `DoctorPatientAssignment`, `RefreshToken` exactly as §4.4.1–4.4.3. | `app/models/enums.py`, `app/models/user.py`, `app/models/__init__.py` |
| 1.5 | Alembic (async template): `alembic init -t async alembic`; `env.py` reads `DATABASE_URL` from settings, `target_metadata = Base.metadata`, `render_as_batch=True`, `compare_type=True`. Generate `0001_phase1_users`. | `alembic/`, `alembic.ini` |
| 1.6 | Error foundation: `AppError` hierarchy + all codes of §5.0.1, handlers for `AppError`, `RequestValidationError`, `StarletteHTTPException`, `Exception`; `RequestIdMiddleware` (accept a valid inbound `X-Request-ID`, otherwise generate UUID4, store in `request.state.request_id`, echo in response header). | `app/core/errors.py`, `app/core/middleware.py` |
| 1.7 | Security helpers (§3.2 `core/security.py`): bcrypt via passlib, `create_access_token`, `create_refresh_token`, `decode_token`, `hash_refresh_token`. | `app/core/security.py` |
| 1.8 | Pydantic schemas of §5.0.2–5.0.3 (`Page`, auth, user, assignment) with the password policy validator. | `app/schemas/common.py`, `auth.py`, `user.py` |
| 1.9 | Services: `auth_service` (register, login, refresh rotation + reuse detection, logout, validate, change password), `user_service` (U1–U11 logic, `assert_doctor_patient_access`, `list_assigned_patient_ids`), **no-op** `notification_service` stub (§7.0). | `app/services/*.py` |
| 1.10 | Dependencies: `get_current_user` (re-reads user, rejects inactive, maps JWT errors), `require_roles(*roles)`, `require_verified_doctor`, `PaginationParams`. | `app/api/deps.py` |
| 1.11 | Routers `auth.py` (A1–A8), `users.py` (U1–U11), `health.py`; `v1/router.py`; `main.py` `create_app()` with CORS, body-size limit middleware (413), routers, handlers. | `app/api/v1/*.py`, `app/main.py` |
| 1.12 | `db/seed.py::seed_admin` (idempotent, from `FIRST_ADMIN_*`) and `scripts/seed.py` CLI. | `app/db/seed.py`, `scripts/seed.py` |
| 1.13 | Tests (see below) incl. `tests/test_migrations.py`. | `tests/` |

### Definition of Done

- [ ] All endpoints A1–A8, U1–U11 and `/health`, `/health/ready` behave exactly as §5 (status codes, schemas, error codes).
- [ ] Doctors can read **only** actively assigned patients; ending an assignment removes access **immediately** (`404`).
- [ ] Deactivating a user invalidates their existing access tokens immediately (`403 ACCOUNT_DISABLED`) and revokes their refresh tokens.
- [ ] Refresh rotation works; replaying a rotated refresh token revokes all of the user's refresh tokens.
- [ ] No response ever contains FastAPI's default `{"detail": …}` body; every error has `error_code, message, details, timestamp, request_id` and the `X-Request-ID` header is present.
- [ ] `alembic upgrade head` creates the schema on an empty SQLite DB and `tests/test_migrations.py` finds **no** differences between migrations and models.
- [ ] Swagger UI (`/docs`) lists all routes; **Authorize** works through `POST /auth/token`.

### Tests & verification

```bash
ruff check .
pytest tests/phase1 -v
pytest tests/test_migrations.py -v
```

| File | Must cover |
|---|---|
| `tests/phase1/test_health.py` | liveness; readiness `200`; readiness `503` when the DB is unavailable (override dependency). |
| `tests/phase1/test_security_utils.py` | hash/verify; wrong password; JWT claims (`sub, role, type, jti, iat, exp`); tampered/expired/wrong-type token; refresh hash is SHA-256 hex. |
| `tests/phase1/test_auth.py` | register patient `201`; register doctor ⇒ `is_verified=false`, license required; duplicate e-mail (case-insensitive) `409`; weak/over-long password `422`; admin role self-registration `422`; login success; wrong password and unknown e-mail give identical `401`; disabled account `403`; `auth/token` form login; refresh rotation; reuse detection; expired access token ⇒ `TOKEN_EXPIRED`; refresh token used as access token ⇒ `INVALID_TOKEN`; logout idempotent; `validate`; `me`; change-password revokes refresh tokens and rejects wrong current password (`400 WRONG_PASSWORD`). |
| `tests/phase1/test_rbac.py` | **Parametrised matrix** (roles × every Phase-1 endpoint) asserting `200/201/204` vs `401` (no token) vs `403` (wrong role) vs `404` (out of scope). |
| `tests/phase1/test_users_assignments.py` | admin CRUD/filter/pagination; `verify` only for doctors (`NOT_A_DOCTOR`); assign unverified doctor `409`; duplicate assignment `409`; re-activate ended assignment; `doctors/me/patients` and `patients/me/doctors`; patient cannot read another patient (`404`); doctor cannot read unassigned patient (`404`); admin cannot deactivate self. |
| `tests/phase1/test_error_envelope_basic.py` | unknown route, wrong method, validation error: envelope shape, `request_id` equals response header; inbound valid `X-Request-ID` echoed; invalid one replaced. |
| `tests/test_migrations.py` | `alembic upgrade head` on a temp SQLite file, then `alembic.autogenerate.compare_metadata` ⇒ empty diff; `downgrade base` succeeds. |

---

## Phase 2 — Rehabilitation Plans & Exercise Catalog Management

**Goal:** the exercise catalog (with biomechanical definitions) and personalised rehabilitation plans, with full CRUD, validation and role-scoped access.

**References:** §4.4.4–4.4.6, §5.0.4, §5.3, §6.1, §6.11.

### Tasks

| # | Task | Files |
|---|---|---|
| 2.1 | `utils/landmarks.py`: `LANDMARK_NAMES`, `LANDMARK_INDEX`, `mirror`, `mirror_triplet`, `active_sides(laterality)`, `RULE_LANDMARKS`, `derive_required_landmarks(exercise_like)` per §6.1. | `app/utils/landmarks.py` |
| 2.2 | Models `Exercise`, `RehabilitationPlan`, `PlanExercise` (§4.4.4–4.4.6) + migration `0002_phase2_exercises_plans`. | `app/models/exercise.py`, `plan.py` |
| 2.3 | Schemas of §5.0.4 with **all validators** of §5.0.4 (exercise rules, plan dates, schedule uniqueness, override merge validation). | `app/schemas/exercise.py`, `plan.py` |
| 2.4 | `exercise_service`: CRUD, ownership rules (doctor edits only own; admin all), recompute `required_landmarks` on create/update, soft delete, filters. | `app/services/exercise_service.py` |
| 2.5 | `plan_service`: create/read/update, add/update/remove/reorder plan exercises, **`resolve_effective_targets(plan_exercise, exercise) -> EffectiveTargets`** (null override ⇒ inherit; compensation overrides replace by `code`, add new codes; re-validate merged values; recompute `required_landmarks` from effective rules), status-transition rules, `version` bump, scope checks via `user_service.assert_doctor_patient_access`, call `notification_service.notify` (stub). | `app/services/plan_service.py` |
| 2.6 | Routers `exercises.py` (E1–E5), `plans.py` (P1–P11); include in `v1/router.py`. | `app/api/v1/exercises.py`, `plans.py` |
| 2.7 | Seed: `seed_exercises` (idempotent upsert by `code`, the four exercises of §6.11) and `seed_demo` (demo doctor, demo patient, assignment, one active plan with `shoulder_abduction` and `knee_flexion_squat`) behind `--demo`. | `app/db/seed.py`, `scripts/seed.py` |
| 2.8 | Tests (below). | `tests/phase2/` |

### Definition of Done

- [ ] E1–E5 and P1–P11 behave exactly as §5.3; every validator rule of §5.0.4 has a failing-input test.
- [ ] `required_landmarks` is derived server-side and always contains the four anchors; for `shoulder_abduction` it equals the sorted union of anchors, left/right hip-shoulder-elbow, left/right shoulder-elbow-wrist and the rule landmarks.
- [ ] A plan override that makes the merged exercise invalid (e.g. `tolerance` larger than half the ROM) is rejected with `422` naming the field.
- [ ] Doctors create/read/update plans only for **actively assigned** patients (others ⇒ `404`); patients read only their own plans; admin needs a valid `doctor_id`.
- [ ] `GET /patients/me/targets` returns fully resolved `effective` targets only for `active` plans whose date range contains today (UTC).
- [ ] Every plan/plan-exercise mutation bumps `version`; `completed` plans are terminal.
- [ ] Seed script is idempotent (running twice creates no duplicates).

### Tests & verification

```bash
ruff check .
pytest tests/phase2 -v
pytest -q
```

| File | Must cover |
|---|---|
| `tests/phase2/test_exercise_schemas.py` | each validator (angle ordering, tolerance, durations, left-prefix rule, distinct landmarks, unique rule codes, `bilateral_asymmetry` on unilateral exercise ⇒ `422`); `derive_required_landmarks` for all four seeds incl. mirroring for `right`/`bilateral`. |
| `tests/phase2/test_effective_targets.py` | inherit vs override; compensation override replace/add; invalid merge rejected; `target_peak/rest/rom` for `increase` and `decrease`; `expected_reps = sets × reps`. |
| `tests/phase2/test_exercises_api.py` | create as admin/verified doctor; patient `403`; unverified doctor `403 DOCTOR_NOT_VERIFIED`; duplicate code `409`; doctor edits only own exercise (`404` for others'), admin edits any; soft delete hides from default listing; filters + pagination; patient can read inactive exercise only if in own plan. |
| `tests/phase2/test_plans_api.py` | create with overrides; add/update/remove/reorder (permutation check); `PLAN_REQUIRES_EXERCISE`; `EXERCISE_ALREADY_IN_PLAN`; status transitions incl. `INVALID_PLAN_TRANSITION`; `version` increments; patient endpoints `P9–P11` (status filter, date window). |
| `tests/phase2/test_plan_authorization.py` | unassigned doctor `404`; patient reading another patient's plan `404`; ended assignment removes doctor access; admin without `doctor_id` `422`; doctor sending a different `doctor_id` `422`. |
| `tests/phase2/test_seed.py` | idempotency and content of the four seed exercises against §6.11. |

---

## Phase 3 — Motion Data Ingestion & Validation

**Goal:** the complete session lifecycle (`start` → `batches` → `finalize`/`abort`) with rigorous validation, and a pure preprocessing module that turns raw frames into a normalised, uniformly sampled `PreparedSeries`.

**References:** §1.6, §4.4.7–4.4.8, §5.0.5, §5.4 (all of it), §6.2, §7.0.2.

### Tasks

| # | Task | Files |
|---|---|---|
| 3.1 | Models `ExerciseSession`, `SessionBatch` (§4.4.7–4.4.8; summary/score columns nullable) + migration `0003_phase3_sessions`. | `app/models/session.py` |
| 3.2 | Schemas `motion.py` (§5.0.5) with validators: finite numbers, visibility `[0,1]`, coordinate ranges per `landmark_source`, landmark **dict (names or index strings) or list of 33** normalised into a canonical name dict, `SessionStart` width/height requirement; `session.py` (`SessionRead`, `QualityReport`, `SessionStarted`, `SessionAnalysisRead`, `FinalizeRequest`). | `app/schemas/motion.py`, `session.py` |
| 3.3 | `utils/synthetic.py` exactly per §7.0.2 (+ unit tests of the generator: ground-truth angle equals the closed form). | `app/utils/synthetic.py` |
| 3.4 | `preprocessing.py` implementing P1–P8 of §6.2 (**pure**), plus `DataQualityError`. | `app/services/preprocessing.py` |
| 3.5 | `motion_ingestion.py`: the 11 checks of §5.4.2 in the specified order, canonical JSON hashing (`sha256` of the sorted-key JSON of the request body), gzip persistence, counters update, idempotent replay. | `app/services/motion_ingestion.py` |
| 3.6 | `session_service`: `start_session` (rules §5.4.1 incl. lazy sweep), `abort_session`, `finalize_session` up to preprocessing (compare-and-set `in_progress → finalizing`, load/decompress batches, run `preprocess` in `run_in_threadpool`, persist `quality`, `duration_ms`, `effective_fps`, `finalized_at`; on `DataQualityError` ⇒ `failed` + `422 INSUFFICIENT_DATA_QUALITY`). Analysis is injected through a small `AnalysisRunner` protocol whose default implementation is a **no-op** (`analysis_status='not_run'`, `review_status='not_applicable'`, empty reps/deviations) — Phase 4 swaps it. | `app/services/session_service.py` |
| 3.7 | Routers S1–S6 in `sessions.py`; `BodySizeLimitMiddleware` verified for `413`. | `app/api/v1/sessions.py` |
| 3.8 | Tests (below). | `tests/phase3/` |

### Definition of Done

- [ ] S1–S6 behave exactly as §5.4; every row of the validation table in §5.4.2 has a dedicated test.
- [ ] Illegal transitions (batches into `completed`/`failed`/`aborted`/`finalizing`, double finalize, abort after finalize) ⇒ `409 INVALID_SESSION_STATE`; other patients/doctors/admins cannot ingest (`404`/`403`).
- [ ] Batch replay with the same `batch_seq` and identical body returns `202` with `duplicate_batch=true` and does **not** change counters; different body ⇒ `409 BATCH_CONFLICT`; a skipped sequence number ⇒ `409 BATCH_SEQUENCE_ERROR` with `details.expected_batch_seq`.
- [ ] Duplicate and out-of-order timestamps are dropped and reported; > 20 % dropped ⇒ whole batch rejected; low-confidence frames are accepted and counted; frame gaps produce `gap_warnings` but never reject.
- [ ] `preprocess` returns a series on an exact 30 Hz axis starting at `t_ms[0] == 0`, with correct aspect-ratio handling, gap-limited interpolation (≤ 300 ms interpolated, longer masked as `NaN`) and torso-normalised coordinates; quality gate failures raise `DataQualityError` and map to `422 INSUFFICIENT_DATA_QUALITY` with the session in `failed`.
- [ ] `preprocessing.py` has **no** FastAPI/SQLAlchemy imports (assert with a test that scans its imports) and ≥ 95 % line coverage.

### Tests & verification

```bash
ruff check .
pytest tests/phase3 -v
pytest tests/phase3 --cov=app/services/preprocessing --cov-report=term-missing
pytest -q
```

| File | Must cover |
|---|---|
| `tests/phase3/test_synthetic_generator.py` | determinism by seed; true angle equals closed form; lean/asymmetry/low-visibility/dropped-window options. |
| `tests/phase3/test_preprocessing.py` | aspect ratio: the same true 90° elbow generated for `1000×1000` and `1280×720` is recovered identically after P4; translation + uniform scale invariance of normalised output; uniform axis (`np.diff(t_ms) == 1000/30`); masking by visibility; gap ≤ 300 ms interpolated vs 400 ms masked; `FPS_MISMATCH` and `LOW_CONFIDENCE_HIGH` warnings; each quality-gate failure (`FPS_TOO_LOW`, `TOO_FEW_USABLE_FRAMES`, `LOW_CONFIDENCE_RATIO_TOO_HIGH`, `INVALID_TORSO_SCALE`); `resample_series` unit tests; purity (import scan). |
| `tests/phase3/test_session_lifecycle.py` | happy path start → 3 batches → finalize (`completed`, quality populated); abort; second `start` ⇒ `SESSION_ALREADY_IN_PROGRESS`; stale session auto-aborted by lazy sweep (monkeypatched clock); `PLAN_NOT_ACTIVE` (paused plan, out-of-range dates); exercise not in plan ⇒ `404`; inactive exercise ⇒ `EXERCISE_INACTIVE`; `SessionStarted` carries `required_landmarks`, `next_batch_seq=0`. |
| `tests/phase3/test_batch_validation.py` | **table-driven** over §5.4.2: malformed JSON, NaN, wrong landmark list length, unknown key, visibility out of range ⇒ `422`; missing required joint ⇒ `MOTION_VALIDATION_FAILED` with `frame_index` + `missing_landmarks`; low-confidence accepted/counted; duplicate and out-of-order timestamps (within a batch and across batches); drop ratio > 0.2; `batch_seq` idempotency/conflict/sequence error; `> MAX_FRAMES_PER_BATCH` and `> MAX_BODY_BYTES` ⇒ `413`; `MAX_FRAMES_PER_SESSION` ⇒ `413`; index-keyed and list landmark forms accepted. |
| `tests/phase3/test_session_authorization.py` | no token `401`; doctor/admin calling S1–S4 `403`; other patient `404`; doctor can `GET` only assigned patients' sessions; admin can `GET` all. |

---

## Phase 4 — Biomechanical Analysis & Session Evaluation

**Goal:** the pure analysis engine and its integration into `finalize`: filtering, joint angles/kinematics, repetition segmentation and validation, compensation detection with timestamped severity-graded deviations, and the composite score.

**References:** §4.4.9–4.4.10, §5.0.6, §5.4.3, §6.3–§6.10.

### Tasks

| # | Task | Files |
|---|---|---|
| 4.1 | Models `SessionRepetition`, `SessionDeviation` (§4.4.9–4.4.10) + migration `0004_phase4_analysis`. | `app/models/analysis.py` |
| 4.2 | `biomechanics.py` implementing §6.3–§6.10 **in this order**, each function individually unit-tested: `finite_runs`, `smooth_series`/`smooth_landmarks` (B1), `joint_angle_deg`, `angular_velocity`, `compute_angles` (B2–B3), `segment_repetitions`, `group_sets`, `evaluate_repetitions` (B4–B5), `compute_compensation_metrics`, `detect_time_series_deviations`, `detect_rep_level_deviations`, `apply_compensation_invalidation` (B6–B7), `compute_scores` (B8), `analyze`. Constants live in `AnalysisConfig` (§6.3). | `app/services/biomechanics.py` |
| 4.3 | `AnalysisConfig.from_settings(settings)`. | `app/services/biomechanics.py` |
| 4.4 | Replace the no-op `AnalysisRunner` in `session_service.finalize_session`: build `EffectiveTargets` from `targets_snapshot`, run `analyze` in `run_in_threadpool`, persist summary columns (§6.9.1), repetition and deviation rows, set `analysis_status='succeeded'`, `analysis_version`, `review_status='pending'`; on any exception ⇒ `failed`, `analysis_error`, log, `500 ANALYSIS_FAILED`. The returned `traces` are not stored until Phase 5. | `app/services/session_service.py` |
| 4.5 | Schemas `SessionSummary`, `RepetitionRead`, `DeviationRead`; endpoints S7, S8, S9 (read from DB); `SessionRead.summary` populated. | `app/schemas/session.py`, `app/api/v1/sessions.py` |
| 4.6 | Call `notification_service.notify` (still the stub) for `session_completed` with the severity rule of §5.6.2 so Phase 6 only swaps the implementation. | `app/services/session_service.py` |
| 4.7 | Tests (below). | `tests/phase4/` |

### Definition of Done

- [ ] `biomechanics.py` and `preprocessing.py` import neither FastAPI nor SQLAlchemy; analysis is deterministic (two runs ⇒ identical `AnalysisResult`).
- [ ] On a clean synthetic 10-rep `shoulder_abduction` (σ = 0.002, 30 FPS): exactly 10 reps detected; peak-angle error ≤ 3° versus ground truth; peak-time error ≤ 150 ms; angular-velocity peak within 10 % of the analytic maximum; `score_overall ≥ 95`.
- [ ] Every formula in §6.4–§6.8 is covered by a test with hand-computed expected values (including the worked example: `R=80, M=94.1, S=93.5, ΣW=18 ⇒ 77.9`).
- [ ] Severity thresholds, merge/min-duration filtering, baseline correction, `allow_overshoot`, 2D skipping of `trunk_forward_lean`, set grouping and `COMPENSATION_HIGH` invalidation behave as specified.
- [ ] `POST /sessions/{id}/finalize` returns the full `SessionAnalysisRead`; DB row counts for reps/deviations equal the response; `S7–S9` return the same data.
- [ ] Analysing 3 000 frames takes < 1 s (`@pytest.mark.slow` test).

### Tests & verification

```bash
ruff check .
pytest tests/phase4 -v
pytest tests/phase4 --cov=app/services/biomechanics --cov-report=term-missing   # ≥ 95 %
pytest -q
```

| File | Must cover |
|---|---|
| `tests/phase4/test_angles.py` | right angle = 90°, straight = 180°, folded = 0°; 2D ≡ 3D for planar points; degenerate vectors ⇒ `NaN`; `NaN` propagation; angle invariance under translation/uniform scale/rotation. |
| `tests/phase4/test_filtering.py` | SG preserves a 0.5 Hz sine (error < 1 %) and reduces white-noise variance; derivative of a linear ramp equals the slope; `NaN` runs filtered independently; every fallback row of the §6.4 table; Butterworth path, zero phase and short-run fallback; `none` is identity. |
| `tests/phase4/test_segmentation.py` | clean 10 reps ⇒ 10; with noise ⇒ 10; `decrease` direction (squat); 3 sets × 10 with 6 s gaps ⇒ `set_index` 1/2/3; truncated first/last rep flagged `INCOMPLETE_REP`; no motion ⇒ 0 reps + `NO_REPETITIONS_DETECTED`; reps shorter than `min_rep_duration_ms` still detected (distance = 500 ms); onset/offset at the 10 % threshold. |
| `tests/phase4/test_validity_and_rep_deviations.py` | peak 120° vs 150±10 ⇒ `ROM_INSUFFICIENT` + `insufficient_rom` with severity from `achieved` fractions (0.9/0.7/0.4 ⇒ low/medium/high); overshoot with `allow_overshoot` true/false; 1.5 s rep ⇒ `TOO_FAST` + `rushed_cadence` (severity by ratio); 6.5 s ⇒ `TOO_SLOW`; `TRACKING_LOSS` when > 20 % masked; cadence deviations not emitted for incomplete reps. |
| `tests/phase4/test_compensation.py` | lean 14°/18°/25° vs threshold 12° ⇒ low/medium/high; lean 8° ⇒ none; 150 ms spike dropped by min-duration; two runs 150 ms apart merged; camera tilt of 5° neutralised by baseline; deviation interval lies inside its rep window and `rep_index` is set; high severity ⇒ rep invalid `COMPENSATION_HIGH`; knee valgus medial vs lateral displacement; `bilateral_asymmetry` with `right_peak_deg` lower by 30°; 2D session skips `trunk_forward_lean` with warning. |
| `tests/phase4/test_symmetry.py` | identical sides ⇒ 100; `ROM_L=120, ROM_R=90` ⇒ `asymmetry_pct = 28.57`, score 71.43; unilateral ⇒ `None`. |
| `tests/phase4/test_scoring.py` | perfect ⇒ ≥ 95; worked example ⇒ 77.9; penalty cap 25; unilateral weights; no reps ⇒ 0 and `poor`; bands at 85/70/50; `EXTRA_REPS_BEYOND_PRESCRIPTION`. |
| `tests/phase4/test_finalize_analysis.py` | end-to-end through HTTP with synthetic frames in several batches; response and DB consistency; `S7–S9`; `failed` path when `analyze` is monkeypatched to raise (`500 ANALYSIS_FAILED`, session `failed`); determinism; `@slow` performance test. |

---

## Phase 5 — Persistence & Longitudinal Progress Aggregation

**Goal:** complete persistence (trace artefacts, doctor-feedback table, integrity, indexes) and the longitudinal analytics endpoints.

**References:** §4.4.11–4.4.12, §5.4 (S5, S10), §5.5, §6.9.4.

### Tasks

| # | Task | Files |
|---|---|---|
| 5.1 | `trace_store.py`: `TraceStore` protocol (`save(session_id, arrays, meta) -> TraceRef`, `load(ref) -> dict[str, ndarray]`, `delete(ref)`), `LocalFileTraceStore` writing `np.savez_compressed` to `{TRACE_STORAGE_DIR}/{session_id}.npz` atomically (write to temp file then `os.replace`), computing `sha256` and size; `load` verifies the checksum. | `app/services/trace_store.py` |
| 5.2 | Models `SessionTrace`, `DoctorFeedback` (§4.4.11–4.4.12) + migration `0005_phase5_traces_feedback`. | `app/models/session.py`, `feedback.py` |
| 5.3 | `finalize_session` saves the analysis `traces` (all arrays of §6.9.4 incl. `lm__*`) through the store and inserts `session_traces`; honour `PURGE_RAW_BATCHES_AFTER_ANALYSIS`. Failure to store a trace MUST NOT fail the session (log `trace.save.failed`, session still `completed`). | `app/services/session_service.py` |
| 5.4 | Endpoint S10 `GET /sessions/{id}/trace` (series whitelist, `max_points` strided down-sampling, `NaN → null`); complete S5 filters (`review_status`, `has_high_severity`, date range, sorting). | `app/api/v1/sessions.py` |
| 5.5 | `progress_service.build_progress_report` implementing §5.5.1 exactly (fetch only summary columns + deviation counts; group in Python; polyfit slopes). Endpoints G1, G2, G3 (`admin.py`). Schemas `analytics.py`. | `app/services/progress_service.py`, `app/api/v1/progress.py`, `admin.py` |
| 5.6 | Verify all indexes of §4.4 exist in the migrations; add an index-presence test. | `alembic/versions/` |
| 5.7 | Tests (below), including a test helper that inserts historical completed sessions/deviations directly in the DB (`factories.create_completed_session(...)`). | `tests/phase5/` |

### Definition of Done

- [ ] Every finalized session has exactly one `session_traces` row and a readable `.npz` whose checksum matches; `GET /sessions/{id}/trace` returns down-sampled series with ≤ `max_points` points and `null` for masked samples.
- [ ] Listing/summary queries never load `payload_gz` or trace data (verified by capturing SQL statements in a test).
- [ ] Deleting a session cascades to batches, reps, deviations, trace row and feedback rows.
- [ ] `GET /patients/{id}/progress` returns ROM trend, adherence, accuracy/symmetry trends and deviation trends exactly as defined in §5.5.1, for configurable ranges, exercise/plan filters and day/week/month granularity.
- [ ] Scope: a patient can only request own progress (others ⇒ `404`); a doctor only for actively assigned patients; admin any.
- [ ] 500 historical sessions aggregate in < 1 s (`@pytest.mark.slow`).

### Tests & verification

```bash
ruff check .
pytest tests/phase5 -v
pytest -q
```

| File | Must cover |
|---|---|
| `tests/phase5/test_trace_store.py` | save/load round-trip equality; atomic write; checksum mismatch detected; missing file ⇒ `404` via API; `delete`. |
| `tests/phase5/test_persistence.py` | finalize creates trace row; cascade delete; `PURGE_RAW_BATCHES_AFTER_ANALYSIS`; trace failure does not fail the session; list queries do not select `payload_gz` (SQL capture); index-presence test. |
| `tests/phase5/test_trace_api.py` | `series` whitelist ⇒ `422` on unknown; down-sampling bound; bilateral-only series absent for unilateral; authorisation matrix. |
| `tests/phase5/test_progress_aggregation.py` | **pure unit tests** of the aggregator with fixture rows: ISO-week Monday boundaries and month grouping; ROM trend values; adherence for schedule `MON,WED,FRI` over 4 weeks ⇒ expected `12 × n_exercises`; paused plan excluded; rate capped at 1; deviation trend `improving/stable/worsening/insufficient_data` and `change_pct`; slopes with ≥ 3 periods vs `null`; empty range ⇒ zeros/empty lists. |
| `tests/phase5/test_progress_api.py` | scope matrix; `from > to` and range > 366 days ⇒ `422`; filters; granularity; `/patients/me/progress` alias. |
| `tests/phase5/test_admin_overview.py` | counts by role/status; non-admin `403`. |

---

## Phase 6 — Clinical Review, Notifications & Error Handling

**Goal:** the complete doctor ↔ patient feedback loop with real-time notifications, plus centralised structured logging and graceful error handling.

**References:** §4.4.13, §5.0.7, §5.6, §5.0.1, §1.5.

### Tasks

| # | Task | Files |
|---|---|---|
| 6.1 | Model `Notification` (§4.4.13) + migration `0006_phase6_notifications`. | `app/models/notification.py` |
| 6.2 | **Real** `notification_service`: `notify(db, user_id, type, severity, title, body, data) -> Notification` (adds the row, no commit, returns it) and `dispatch(notifications)` (called by the use-case **after** commit; pushes through `ws_manager`, swallowing/logging all push errors); REST helpers (list/unread-count/mark-read/read-all). Wire **every** event of the matrix in §5.6.2 (verify, assign, plan created/updated, session completed with the severity rule, feedback). | `app/services/notification_service.py` |
| 6.3 | `ws_manager.ConnectionManager` (`connect`, `disconnect`, `send_to_user`, heartbeat task) and the WebSocket route `/ws/notifications` with the exact protocol of §5.6.2 (accept → auth → `hello` → loop handling `pong`/`ack`; close 4401/4403). | `app/services/ws_manager.py`, `app/ws/notifications.py` |
| 6.4 | `feedback_service.submit_feedback` (F1): scope + `completed` check, validate every `plan_exercise_id` belongs to the session's plan, apply adjustments through `plan_service` in the **same transaction** (all-or-nothing), record `plan_adjustments_applied` with effective before/after values, `review_status='reviewed'`, `reviewed_at`, bump plan `version`, notify the patient (`feedback_received` and, when adjustments exist, `plan_updated`). Endpoints F1–F4 and N1–N4. | `app/services/feedback_service.py`, `app/api/v1/feedback.py`, `notifications.py` |
| 6.5 | **Structured logging:** `core/logging.py` with structlog (`LOG_FORMAT` = `json` or `console`), contextvars `request_id`, `user_id`, `role`; `AccessLogMiddleware` emitting one `http.request` event per request (method, path template, status, duration_ms); redaction processor removing `password`, `token`, `refresh_token`, `authorization`, `landmarks`, `payload`. Emit the events of the catalogue below from the services. | `app/core/logging.py`, `app/core/middleware.py` |
| 6.6 | **Global error handling hardening:** unhandled exceptions ⇒ `500 INTERNAL_ERROR` envelope with generic message and `error` log including stack trace and `request_id`; exceptions inside WebSocket handlers are logged and close with `1011`; ensure 401/403/404/405/413/422 all use the envelope. | `app/core/errors.py` |
| 6.7 | Update `scripts/simulate_session.py` to run the whole loop (patient session → doctor feedback → patient reads feedback and notifications). | `scripts/simulate_session.py` |
| 6.8 | Tests (below) and a final review of the **Global Definition of Done**. | `tests/phase6/` |

**Log event catalogue** (structured keys; never log secrets, tokens, passwords or landmark data):

| Event | Level | Fields |
|---|---|---|
| `http.request` | info | `method, path, status_code, duration_ms, user_id?, role?` |
| `auth.login.success` / `auth.login.failure` | info / warning | `user_id` / `email_hash` (SHA-256 prefix), `reason` |
| `auth.token.invalid` | warning | `reason` (`expired`, `bad_signature`, `wrong_type`, …) |
| `auth.refresh.reuse_detected` | warning | `user_id` |
| `authz.denied` | warning | `user_id, role, resource, action` |
| `session.started` | info | `session_id, patient_id, exercise_code` |
| `session.batch.accepted` / `session.batch.rejected` | info / warning | `session_id, batch_seq, accepted, dropped, low_confidence` / `reason` |
| `session.finalize.started` / `.completed` / `.failed` | info / info / error | `session_id, frames, duration_ms` |
| `analysis.run.started` / `.completed` / `.failed` | info / info / error | `session_id, duration_ms, reps, valid_reps, score, high_deviations` / `error` (+ stack) |
| `trace.save.failed` | error | `session_id` |
| `feedback.submitted` | info | `session_id, doctor_id, adjustments` |
| `notification.created` | info | `notification_id, user_id, type, severity` |
| `notification.ws.pushed` / `notification.ws.failed` | debug / warning | `user_id, connections` / `error` |
| `ws.connected` / `ws.disconnected` | info | `user_id, connections` |
| `unhandled_exception` | error | `path, method, error_type` (+ stack) |

### Definition of Done

- [ ] F1–F4, N1–N5 behave exactly as §5.6; the event matrix of §5.6.2 is fully wired and each row has a test.
- [ ] **Plan adjustments are atomic**: if any adjustment is invalid nothing is persisted (no feedback row, no plan change, no notification).
- [ ] A completed session with a `high` deviation produces a `critical` `session_completed` notification for **every active assigned doctor** and **none** for unassigned doctors.
- [ ] Notifications are persisted before the push; a failing WebSocket never breaks the HTTP request; REST polling with `since` returns exactly the new notifications.
- [ ] Every error path returns the envelope; unhandled exceptions return a generic message and are logged with the same `request_id` that the client received.
- [ ] Logs contain no passwords, tokens or landmark payloads (tested with a log-capturing fixture).
- [ ] `scripts/simulate_session.py` runs the full loop against a live server without errors.

### Tests & verification

```bash
ruff check .
pytest tests/phase6 -v
pytest --cov=app --cov-report=term-missing
```

| File | Must cover |
|---|---|
| `tests/phase6/test_feedback_api.py` | F1 happy path (notes, corrections, pain/effort flags, follow-up); not assigned ⇒ `404`; unverified doctor `403`; session not completed ⇒ `SESSION_NOT_REVIEWABLE`; adjustments applied (before/after, version bump, `updated_targets`); invalid adjustment ⇒ nothing persisted; `plan_exercise_id` of another plan ⇒ `422`; F2/F4 visibility (patient own only, admin read-only); admin cannot POST (`403`). |
| `tests/phase6/test_review_queue.py` | pending/reviewed filtering; ordering (`has_high_severity DESC, finalized_at ASC`); only assigned patients; review status flips after first feedback. |
| `tests/phase6/test_notification_events.py` | each row of the event matrix incl. severity rules (`critical`/`warning`/`info`, pain ≥ 7) and recipient sets. |
| `tests/phase6/test_notifications_rest.py` | list/unread-count/read/read-all; `since` polling; users never see others' notifications (`404` on foreign id). |
| `tests/phase6/test_ws_notifications.py` | sync `TestClient`: valid token ⇒ `hello`; invalid ⇒ error message + close 4401; inactive ⇒ 4403; push on session completion and on feedback; multiple connections; `ack` marks read; dead socket removal; heartbeat `ping`; manager unit tests with fake sockets. |
| `tests/phase6/test_error_envelope.py` | every status class; unhandled exception via a test-only route ⇒ `500` envelope, `request_id` equals header; `DEBUG` details only in non-production. |
| `tests/phase6/test_logging.py` | `http.request` fields, correlation id present on all events of a request, redaction, auth failure logged. |
| `tests/phase6/test_e2e_flow.py` | **Full scenario:** admin verifies doctor and assigns patient → doctor creates plan → patient starts session, streams synthetic batches, finalizes → doctor receives notification, reads analysis/reps/deviations/trace → doctor submits feedback with a plan adjustment → patient receives notifications, reads feedback and updated targets → patient and doctor read progress. |

### Global Definition of Done (project complete)

- [ ] `pytest` is green from a clean checkout on Windows PowerShell **and** Linux/macOS using only the commands in §8; coverage ≥ 85 % overall, ≥ 95 % for `biomechanics.py` and `preprocessing.py`.
- [ ] `alembic upgrade head` on an empty database produces the §4 schema; migrations `0001`–`0006` exist; the migration/metadata diff test passes; the app also starts against PostgreSQL (`postgresql+asyncpg://…`) with the same migrations.
- [ ] Every endpoint of §5 exists, is visible in `/docs`, is covered by tests and enforces the permission matrix of §1.3.
- [ ] `ruff check .` reports no issues; no TODO/FIXME left in `app/`; `docs/DECISIONS.md` lists every decision taken where this README was silent.

## 7.7 Requirement coverage matrix

| Requirement (from the 6 functional phases) | Implemented in |
|---|---|
| FastAPI service, `.env` config, DB connectivity, modular `/api/v1` routing | Phase 1 (1.1–1.3, 1.11), §2.4, §3 |
| Registration, login, refresh/validation, 3 roles RBAC | Phase 1 (1.7–1.10), §5.1, §1.3 |
| Patients only own data; doctors only assigned patients; admin oversight/assignments | Phase 1 (1.9), §1.7 scoping rule, §5.2, tests `test_rbac`, `test_*_authorization` |
| Exercise catalog fields (joints, landmark triplets, angle ranges, reps, sets, cadence, compensation rules) | Phase 2, §4.4.4, §5.0.4, §6.11 |
| Plans (assignment, notes, dates, schedule, status, ordered exercises, per-patient overrides) | Phase 2, §4.4.5–4.4.6, §5.3 |
| Patients fetch active/historical plans and targets | Phase 2, P9–P11 |
| Session lifecycle start/batches/finalize | Phase 3, §5.4, §1.6 |
| Strict motion schemas (metadata, monotonic timestamps, joints with x,y,z,visibility) | Phase 3 (3.2), §5.0.5 |
| Rejection rules (malformed, missing joints, low confidence, invalid state, unauthorised) | Phase 3 (3.5), §5.4.2 |
| Out-of-order/duplicate timestamps and frame gaps | Phase 3, §5.4.2 rows 7–10, §6.2 P2/P6 |
| Normalisation (translation/scale) and uniform time axis | Phase 3 (3.4), §6.2 P4–P7 |
| Filtering (Savitzky–Golay/Butterworth, short-sequence fallback) | Phase 4, §6.4 |
| Joint angles, angular velocity, ROM, symmetry | Phase 4, §6.5 |
| Repetition segmentation with `find_peaks` and validity vs plan thresholds | Phase 4, §6.7 |
| Compensation detection with `start_ms/end_ms`, severity and descriptions | Phase 4, §6.6, §6.7.6–6.7.7 |
| Composite 0–100 score | Phase 4, §6.8 |
| Persist users/exercises/plans/sessions/reps/deviations/feedback | Phases 1–6 (§4 tables per phase) |
| Detailed normalised motion traces stored outside summary queries | Phase 5, §4.4.11, §6.9.4 |
| `GET /patients/{id}/progress` (ROM trend, adherence, accuracy/symmetry, deviation trends) | Phase 5, §5.5 |
| Doctor review lists, session inspection, structured feedback, plan auto-adjustment | Phase 6, §5.6.1 |
| Notifications table + WebSocket `/ws/notifications` + REST `/api/v1/notifications` | Phase 6, §5.6.2 |
| Structured logging with correlation IDs; consistent error envelope | Phases 1 (envelope) and 6 (logging, hardening), §5.0.1 |

---

# 8. Setup, Running & Testing Instructions

## 8.1 Prerequisites

- **Python 3.12+** (`python --version`; on Windows `py -3.12 --version`)
- Git
- *(Optional)* PostgreSQL 15+ (or Docker) for the production-like database

## 8.2 `.env.example` (exact content; copy to `.env`)

```dotenv
APP_NAME="Motion Rehab API"
ENVIRONMENT=development
DEBUG=false
API_V1_PREFIX=/api/v1

# SQLite for local development / tests
DATABASE_URL=sqlite+aiosqlite:///./motion_rehab.db
# PostgreSQL (production-ready):
# DATABASE_URL=postgresql+asyncpg://motion:motion@localhost:5432/motion_rehab

# Generate with: python -c "import secrets; print(secrets.token_urlsafe(64))"
SECRET_KEY=change-me-generate-with-secrets-token-urlsafe-64
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
REFRESH_TOKEN_EXPIRE_DAYS=7
BCRYPT_ROUNDS=12

CORS_ORIGINS=["http://localhost:3000","http://localhost:5173"]

FIRST_ADMIN_EMAIL=admin@example.com
FIRST_ADMIN_PASSWORD=ChangeMe123

LOG_LEVEL=INFO
LOG_FORMAT=console
TRACE_STORAGE_DIR=./data/traces
```

All other variables of §2.4 keep their defaults unless overridden here.

## 8.3 Windows PowerShell

```powershell
# 1. Get the code and enter the repository
git clone <your-repo-url> motion-rehab-backend
cd motion-rehab-backend

# 2. Create and activate the virtual environment
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
#    If activation is blocked:  Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
#    (cmd.exe alternative:      .venv\Scripts\activate.bat)

# 3. Install dependencies
python -m pip install --upgrade pip
pip install -r requirements-dev.txt

# 4. Configure the environment
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(64))"   # paste the output into SECRET_KEY in .env

# 5. Create the database schema and seed data
alembic upgrade head
python -m scripts.seed --demo

# 6. Start the API (auto-reload for development)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 7. Open Swagger UI (in a second terminal, venv activated)
Start-Process "http://127.0.0.1:8000/docs"

# 8. Run the tests
pytest
pytest tests/phase1 -v                       # one phase
pytest --cov=app --cov-report=term-missing   # coverage
pytest -m "not slow"                         # skip performance tests
ruff check .
```

## 8.4 Linux / macOS

```bash
# 1. Get the code and enter the repository
git clone <your-repo-url> motion-rehab-backend
cd motion-rehab-backend

# 2. Create and activate the virtual environment
python3.12 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
python -m pip install --upgrade pip
pip install -r requirements-dev.txt

# 4. Configure the environment
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(64))"   # paste the output into SECRET_KEY in .env

# 5. Create the database schema and seed data
alembic upgrade head
python -m scripts.seed --demo

# 6. Start the API
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 7. Open Swagger UI (second terminal)
xdg-open http://127.0.0.1:8000/docs      # macOS: open http://127.0.0.1:8000/docs

# 8. Run the tests
pytest
pytest tests/phase1 -v
pytest --cov=app --cov-report=term-missing
pytest -m "not slow"
ruff check .
```

## 8.5 Migrations (both platforms)

```text
alembic upgrade head                                   # apply all migrations
alembic current                                        # show current revision
alembic revision --autogenerate -m "phaseN_topic"      # create a new migration (then review it!)
alembic downgrade -1                                   # revert the last migration
```

## 8.6 Demo accounts created by `python -m scripts.seed --demo`

| Role | E-mail | Password |
|---|---|---|
| admin | value of `FIRST_ADMIN_EMAIL` | value of `FIRST_ADMIN_PASSWORD` |
| doctor (verified, assigned to the demo patient) | `doctor@example.com` | `DoctorDemo123` |
| patient | `patient@example.com` | `PatientDemo123` |

The demo patient has one active plan containing `shoulder_abduction` and `knee_flexion_squat`.

## 8.7 Smoke tests

**PowerShell**

```powershell
$base = "http://127.0.0.1:8000/api/v1"
$body = @{ email = "patient@example.com"; password = "PatientDemo123" } | ConvertTo-Json
$tok  = Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType "application/json" -Body $body
$h    = @{ Authorization = "Bearer $($tok.access_token)" }
Invoke-RestMethod -Uri "$base/patients/me/targets" -Headers $h | ConvertTo-Json -Depth 6
```

**Linux / macOS**

```bash
BASE=http://127.0.0.1:8000/api/v1
TOKEN=$(curl -s -X POST "$BASE/auth/login" -H "Content-Type: application/json" \
  -d '{"email":"patient@example.com","password":"PatientDemo123"}' \
  | python -c "import sys, json; print(json.load(sys.stdin)['access_token'])")
curl -s "$BASE/patients/me/targets" -H "Authorization: Bearer $TOKEN"
```

**Full simulated session** (after Phase 3/4; both platforms, venv active, server running):

```text
python -m scripts.simulate_session --base-url http://127.0.0.1:8000 --email patient@example.com --password PatientDemo123 --exercise shoulder_abduction --reps 10
```

**WebSocket check** (`websockets` is installed with `uvicorn[standard]`; replace `<ACCESS_TOKEN>`):

```text
python -m websockets "ws://127.0.0.1:8000/ws/notifications?token=<ACCESS_TOKEN>"
```

## 8.8 Optional: PostgreSQL

```text
docker run --name motion-pg -e POSTGRES_USER=motion -e POSTGRES_PASSWORD=motion -e POSTGRES_DB=motion_rehab -p 5432:5432 -d postgres:16
# .env:  DATABASE_URL=postgresql+asyncpg://motion:motion@localhost:5432/motion_rehab
alembic upgrade head
```

(Run it as a single line in PowerShell as well.)

## 8.9 Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Activate.ps1 cannot be loaded because running scripts is disabled` | `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` |
| `AttributeError: module 'bcrypt' has no attribute '__about__'` or bcrypt errors | `bcrypt` must be pinned: `pip install bcrypt==4.0.1` (already in `requirements.txt`). |
| `ValidationError: SECRET_KEY field required` | `.env` missing or `SECRET_KEY` not set — copy `.env.example`. |
| `sqlite3.OperationalError: no such table` | Run `alembic upgrade head`. |
| WebSocket notifications arrive only for some users | Run **one** Uvicorn worker (the connection registry is in-process); use REST polling with `since` for multi-worker setups. |
| `413 PAYLOAD_TOO_LARGE` when posting batches | Send at most `MAX_FRAMES_PER_BATCH` (600) frames and keep the body under `MAX_BODY_BYTES`. |
| `422 MOTION_VALIDATION_FAILED` / missing landmarks | Send every name listed in `required_landmarks` returned by `POST /sessions/start` in **every** frame. |
| Angles look distorted | `video_width_px` / `video_height_px` of the real capture must be passed in `SessionStart` (§6.2 P4). |

---

*End of specification.*
