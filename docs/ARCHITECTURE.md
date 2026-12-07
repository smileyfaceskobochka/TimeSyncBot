# TimeSyncBot Architecture

TimeSyncBot ships as one Docker image with two process roles. The server role
owns the SQLite databases, the VyatSU parser and the data schedulers; the bot
role runs aiogram long polling and reaches the server only over HTTP. Both
roles share the `core` package. Service version: `1.1.0` (`core/version.py`).

## Process roles

`docker/entrypoint.sh` reads `APP_ROLE` and validates the environment for the
selected role. `docker-compose.yml` starts both roles from `timesync:latest`
with `network_mode: host`.

| `APP_ROLE` | Entrypoint | Container | Responsibilities |
| --- | --- | --- | --- |
| `server` | `python server/main.py` | `timesync-server` | FastAPI (uvicorn) on `API_HOST:API_PORT`, the parser scheduler, both SQLite files, the public `/api/v1` API and the internal `/api/v1/internal` API |
| `bot` | `python main.py` | `timesync-bot` | aiogram `Dispatcher` polling, all Telegram handlers, the notification scheduler, the release-notes broadcast. No direct database or parser access |

The bot container declares `depends_on: timesync-server: service_healthy`, so
it starts only after `/api/health` answers. Only the server has a compose
healthcheck; the bot serves no HTTP.

## Package layout

| Package | Contents | Rules |
| --- | --- | --- |
| `core/` | `config.py` (`Settings`, timezone, VyatSU URLs, lesson time slots), `models.py` (SQLModel tables and `UserSettings`), `services.py` (schedule and occupancy formatting), `version.py`, `release_notes.py` | Imported by both roles. Contains no FastAPI, aiogram or repository code |
| `server/` | `main.py`, `scheduler.py`, `api/` (FastAPI app, routers, schemas, middleware, dependencies), `database/repositories.py`, `services/parser/` | The only place that opens SQLite or downloads from VyatSU |
| `tgbot/` | `client/gateway.py` (HTTP repositories), `notification_scheduler.py`, `handlers/`, `keyboards/`, `states/`, `services/` | Telegram-facing only. `tgbot/database/*` and `tgbot/config.py` are compatibility shims that re-export `core` and the gateway |

The server process has no aiogram handlers, never creates a `Bot` and never
polls Telegram, but aiogram is still imported in two modules it loads:
`core/services.py` imports `Bot` and `BaseMiddleware` (unused there) alongside
the shared formatting helpers, and `server/services/parser/progress.py` defines
a Telegram progress reporter that the pipeline imports but does not
instantiate, using its console adapter instead. The bot entrypoint imports no
repository implementation. The split is a deployment convention, not a
machine-enforced one: `docker-compose.yml` sets `APP_ROLE=server` or
`APP_ROLE=bot` with a separate command per container, and the code keeps the
responsibilities apart, but no test or import guard asserts it.

## Data layer

`server/database/repositories.py` defines `DatabaseManager`, which wraps one
synchronous SQLAlchemy engine per SQLite file:

- `PRAGMA journal_mode=WAL` and `PRAGMA synchronous=NORMAL` on every connection.
- `SQLModel.metadata.create_all()` for schema creation, followed by additive
  `ALTER TABLE` migrations (`occupancy.is_free`, `occupancy.group_name`,
  `user` and `group_chats` columns). Existing rows are never dropped.
- Synchronous sessions, because the async SQLite driver adds a greenlet
  dependency that is fragile on newer Python versions.
- Repositories are async wrappers that run the blocking work through
  `asyncio.to_thread`, so the FastAPI event loop stays responsive.

Two files are opened by `server/main.py`:

| File | Setting | Purpose |
| --- | --- | --- |
| `piculi.db` | `config.DB_NAME` = `DB_DIR/piculi.db` | Primary data: users, schedule, occupancy, groups |
| `analytics.db` | `config.ANALYTICS_DB_NAME` = `DB_DIR/analytics.db` | Action log, kept separate so analytics retention never touches primary data |

`DB_DIR` defaults to `./data` and is `/app/data` inside the container, backed by
the `timesyncbot_data` volume. `create_all` gives the analytics file the same
schema, but only `action_logs` is written there.

### Tables

| Table | Model | Purpose |
| --- | --- | --- |
| `user` | `User` | Telegram profile: group binding, role, curator group, settings and favourites as JSON |
| `lesson` | `Lesson` | One parsed lesson row per group, date and pair (subject, teacher, room, subgroup) |
| `tracked_groups` | `TrackedGroup` | Groups enabled for parsing; the catalogue is synced from the VyatSU site |
| `processed_files` | `ProcessedFile` | Hash of each downloaded PDF, so an unchanged file is not parsed again |
| `teacher_curriculum` | `TeacherCurriculum` | Cached curriculum periods per teacher and department, with source URLs |
| `bot_settings` | `BotSetting` | Bot-wide key/value settings |
| `occupancy` | `Occupancy` | Classroom occupancy per building, room, date and pair, with the occupying group |
| `action_logs` | `ActionLog` | Analytics events (`analytics.db`), pruned by the maintenance job |
| `group_chats` | `GroupChat` | Group-chat subscriptions: group, auto-post time, target day, topic, pinning |

## Request path

Handlers never import repositories. They receive gateway objects from
`main.py`, and every call follows the same path:

```
aiogram handler
  -> tgbot/client/gateway.py repository (UserRepository, ScheduleRepository, ...)
  -> httpx.AsyncClient (base_url = SERVER_URL + /api/v1, header X-API-Key: BOT_API_KEY)
  -> FastAPI router mounted at /api/v1/internal
  -> verify_internal_key dependency
  -> server/database/repositories.py
  -> SQLite
```

- `verify_internal_key` returns `401` when the header is missing or wrong and
  `503` when `BOT_API_KEY` is unset, which disables the internal surface.
- A `404` from the server becomes `None` in the gateway; transport errors raise
  `ServerUnavailable`.
- Timeouts are asymmetric: a 10 s connect timeout and a 900 s read timeout,
  because parser runs are proxied synchronously and can take minutes.
- The same gateway classes expose parser control (`run_parser_process`,
  `run_now`, `get_status`, `sync_*`, logs) to the admin handlers.

The public surface (`/api/v1/health`, `/groups`, `/schedule`, `/teachers`,
`/occupancy`, `/meetings`) is read-only, optionally keyed through `API_KEYS`,
and rate limited per key or client IP. Every route is documented in
[API.md](API.md).

## Parser pipeline

`server/services/parser/runner.py::run_pipeline` is the single entry point. It
runs in the server role only:

1. `site_to_pdf.sync_groups_list` refreshes the university group catalogue
   (`tracked_groups`).
2. `site_to_pdf.main_downloader` fetches schedule pages, compares the PDF hash
   with `processed_files` and downloads only changed files.
3. `pdf_parser.parse_schedule_files` extracts `Lesson` rows and
   `save_lessons_to_db` writes them.
4. `occupancy_parser.update_occupancy` refreshes `occupancy`.
5. `teacher_parser` (`TeacherMappingManager`) builds the teacher-to-department
   mapping and curriculum rows from the VyatSU reports, cached in
   `teacher_curriculum` and served through `/api/v1/teachers`.

`site_to_pdf` and `teacher_parser` talk to the outside world. Writes reuse the
engine passed down from `DatabaseManager`; `pdf_parser` falls back to its own
engine on `config.DB_NAME` when none is given. Sessions are opened per write and
closed immediately, never kept alive between runs.

If the VyatSU site is unreachable the server still starts on cached data and
the next scheduled run retries.

## Schedulers

There are two independent APScheduler instances. Both use
`AsyncIOScheduler(timezone=config.tz)` with `TZ` (default `Europe/Moscow`), so
cron triggers and user-facing times agree.

### Server scheduler (`server/scheduler.py`)

| Job id | Trigger | Work |
| --- | --- | --- |
| `daily_sync_job` | daily 05:00 | Full parser pipeline |
| `parser_job` | daily 06:50 | Full parser pipeline (fresh PDFs before the study day) |
| `maintenance_job` | Sunday 04:00 | PDFs older than 5 weeks, lessons older than 26 weeks, analytics logs older than 90 days |
| `occupancy_sync_job` | every 4 hours | Classroom occupancy refresh |

### Bot scheduler (`tgbot/notification_scheduler.py`)

`NotificationSchedulerService` extends the gateway's parser-control proxy and
owns every Telegram-facing recurring job. All three run every minute:

| Job id | Work |
| --- | --- |
| `group_chat_broadcast_job` | Post the schedule to subscribed group chats and topics at their configured time |
| `user_daily_broadcast_job` | Personal daily digest at each user's `notify_daily_time`, with a one-minute catch-up and per-day deduplication |
| `user_lesson_alerts_job` | Reminder `notify_before_minutes` before a lesson starts |

The bot scheduler performs no database or parser work itself: parser status,
manual runs and logs are proxied over the internal API. This is what keeps the
server/client split intact while admin handlers keep their existing method
names.

## Versions and release notes

`core/version.py` is the single source of the version; `pyproject.toml` mirrors
it and `tests/test_version.py` fails when the two drift. On startup the bot
reads `CHANGELOG_SHORT.md`, extracts the section for the running version
(`core/release_notes.py`) and broadcasts it once per version as a background
task (`tgbot/services/release_notes.py`). A missing file or a failed broadcast
logs a warning and never blocks polling.

## Operational behaviour

- Graceful shutdown: both roles handle `SIGTERM`/`SIGINT`, stop their
  schedulers, close HTTP clients and the bot session.
- Health: `GET /api/health` probes the primary database and the teacher mapping
  state, and is used by the compose healthcheck; `/health` is a legacy alias.
- Storage: `data/` and `logs/` live in Docker volumes, so restarts and
  rebuilds keep users, schedules and logs.
- Time: every schedule, digest and cron trigger goes through `zoneinfo`; there
  is no naive local time anywhere in the notification path.

## Related documents

- [API.md](API.md) - every public and internal route.
- [DEPLOY.md](DEPLOY.md) - production deployment, rollback and backups.
- [TESTING.md](TESTING.md) - how to run the test suite.
