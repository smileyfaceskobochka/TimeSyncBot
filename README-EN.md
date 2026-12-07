# TimeSyncBot

[Русская версия](README.md)

A multi-purpose Telegram bot for students and teachers of VyatSU.
It shows the schedule for the day and the week (with subgroups and electives),
finds teachers and their curricula, free classrooms and common windows between
groups, keeps favourites, works in inline mode, and automatically posts the
schedule in Telegram groups and topics.

---

## Features

### Students
- **Schedule for today, tomorrow, the current and the next week** — lesson times, classrooms, teachers and subgroups.
- **Subgroups** — for lessons split into subgroups, the schedule explicitly shows the subgroup number.
- **Official schedule and forecast** — data from approved PDFs is used when available; when it is missing, the bot shows a grid-based forecast and explicitly labels it as non-official.
- **Electives** — a personal choice of subjects from the «Дисциплины по выбору» block (see [Electives](#electives)).
- **Favourite groups and teachers** — quick access to schedules without searching again.
- **Free classrooms** (`/free`) — pick a building, a date and a lesson.
- **Common free windows** (`/meet`) — the intersection of several groups' schedules, for arranging meetings.
- **Group search and switch** (`/search`) — by full name or part of it.
- **Personal notifications** — a morning digest with the schedule and a reminder before a lesson.
- **Inline mode** — send a group's or a teacher's schedule to any chat via `@bot` without adding the bot to the chat.

### Teachers
- **Search by surname** — no need to pick a department or institute first.
- **Institute and department navigation** — a structured teacher catalogue.
- **Teacher schedule** — lessons for today, tomorrow and the whole week.
- **Curriculum** — links to official reports by period in HTML and XML/XLS formats; the current period is highlighted.
- **Lesson summary** — a workload report for a teacher on a selected date.
- **Favourite teachers** — save a teacher for quick access.

### Telegram groups and supergroups
- **Working in groups**: add the bot to a student chat and bind the group with `/setgroup ИВТб-1302`.
- **Automatic posting**: morning or evening delivery of the schedule at a chosen time (`06:30`, `07:00`, `07:30`, `08:00`, `19:00`, `20:00`, `21:00`).
- **Supergroup topic support** (`/settopic`): post the schedule to a chosen forum topic.
- **Message pinning**: automatically pin the digest and/or replies to `/today`.
- **Strict permissions**: only chat **administrators** can change chat settings and bind a group.
- **Quick commands for members**: `/today`, `/tomorrow`, `/week`, `/next_week`.

### Android Widget REST API
- A built-in HTTP REST API (FastAPI) for the Android widget and other clients. The base is `/api/v1`; interactive documentation is at `/api/v1/docs`.
- `GET /api/v1/health` — API and DB health check (the aliases `/health` and `/api/health` are also available).
- `GET /api/v1/groups?q=ИВТ` — group catalogue and search.
- `GET /api/v1/schedule/{group_name}?date=YYYY-MM-DD&days=7` — group schedule (from 1 to 14 days).
- `GET /api/v1/teachers/search?q=Долженкова` — teacher search.
- `GET /api/v1/teachers/{teacher_name}/schedule` — teacher schedule.
- `GET /api/v1/occupancy/buildings`, `/api/v1/occupancy/available-pairs` and `GET /api/v1/occupancy/free-rooms?building=…&pair=…&date=YYYY-MM-DD` — buildings, available lesson pairs and free classrooms.
- `GET /api/v1/meetings/free-slots?groups=Group1,Group2` — common free lessons.
- A key from `API_KEYS` (or `BOT_API_KEY`) in the `X-API-Key` header raises the rate limit; public routes stay open without a key. The bot's internal API `/api/v1/internal/*` is disabled when `BOT_API_KEY` is unset.

---

## Electives

Electives are stored in the user's personal settings:

| Field | Default | Purpose |
|---|---|---|
| `selected_electives` | `[]` | Subjects the user has chosen manually. |
| `hidden_electives` | `[]` | Subjects to hide; calculated automatically on selection. |

How the «Дисциплины по выбору» block is built:

- A **slot** is a specific date and lesson number. Only slots with **more than one subject** (that is, a lesson that really is a choice) go into a block.
- Only slots **from today minus 14 days** onwards are considered — the past two weeks plus all of the future. This keeps stale blocks from previous semesters out.
- A subject set becomes a block only if it occurs in **at least two slots**. A one-off anomaly (a retake, a parser glitch) is not treated as a block.
- Blocks that overlap by subject are merged.
- If there are no blocks in the current period, the same rules (still with the two-slot threshold) are applied to the whole database, so the menu does not go empty between semesters.

Selecting one subject from a block hides the other subjects **of that block**; mandatory lessons and subjects outside the block are unaffected. An empty selection means "show everything". Manage it in **Настройки → Дисциплины по выбору**; there is also a reset button.

---

## Settings

### Personal settings

Opened with the **Настройки** button in the main menu (an inline menu). There is no separate personal `/settings` command — `/settings` works only in group chats and opens the chat settings.

| Field | Default | What it does |
|---|---|---|
| `show_teachers` | `True` | Show teachers in the schedule. |
| `show_building` | `True` | Show the building and classroom. |
| `show_windows` | `True` | Show windows between lessons. |
| `notify_daily` | `False` | Enable the morning digest with the schedule. |
| `notify_daily_time` | `07:30` | Morning digest time (changed with ±30 minute buttons). |
| `notify_before_lesson` | `False` | Enable a reminder before a lesson. |
| `notify_before_minutes` | `15` | How many minutes in advance to warn (changed with ±5 minute buttons, from 0 to 60). |
| `selected_electives` | `[]` | Chosen electives. |
| `hidden_electives` | `[]` | Hidden electives (calculated automatically). |

All schedules, digests and parser jobs use a single time zone. It is set by the `TZ` variable (default `Europe/Moscow`) and applied through `zoneinfo`.

### Group chat settings

Available to chat administrators via `/chat_settings` (aliases `/settings`, `/groupsettings`): automatic posting, posting time, "today / tomorrow", the supergroup topic, pinning the digest, and pinning replies to `/today`.

---

## Bot commands

### In private messages

| Command | Description |
|---|---|
| `/start` | Main menu and group selection |
| `/help` | Help on the bot's features |
| `/schedule` | My schedule: period selection |
| `/today` (`/сегодня`) | Schedule for today |
| `/tomorrow` (`/завтра`) | Schedule for tomorrow |
| `/week` (`/неделя`) | Schedule for the current week |
| `/next_week` (`/nextweek`, `/след_неделя`, `/следующая_неделя`) | Schedule for the next week |
| `/search` | Search a group's schedule |
| `/teacher` | Search a teacher by surname |
| `/free` | Free classrooms |
| `/meet <Group1> <Group2> [Date]` | Common free windows between groups |
| `/favorites` (`/fav`) | Favourite groups and teachers |
| `/feedback` (`/suggest`) | Feedback or a suggestion |

### In group chats

| Command | Who can use it | Description |
|---|---|---|
| `/today` (`/schedule`, `/сегодня`, `/пары`) | All members | Group schedule for today |
| `/tomorrow` (`/завтра`) | All members | Group schedule for tomorrow |
| `/week` (`/неделя`) | All members | Schedule for the current week |
| `/next_week` (`/nextweek`, `/след_неделя`, `/следующая_неделя`) | All members | Schedule for the next week |
| `/help`, `/start` | All members | Help on chat commands |
| `/setgroup <name>` (`/bind`) | Administrators only | Bind an academic group to the chat |
| `/settopic` (`/topic`) | Administrators only | Bind/reset the supergroup topic for posting |
| `/chat_settings` (`/settings`, `/groupsettings`) | Administrators only | Automatic posting, topic and pinning settings |

### For bot administrators (from `ADMIN_IDS`)

| Command | Description |
|---|---|
| `/admin` | Administrator panel |
| `/parser_status` | Background parser status |
| `/parser_run` | Force a schedule refresh |
| `/parser_logs [N]` | The last N parser log lines (20 by default) |
| `/sync_teachers` | Synchronise the teacher list |
| `/sync_occupancy` | Synchronise classroom occupancy |
| `/parser_help` | Help on parser commands |
| `/stop_bot` | Gracefully stop the bot process (SIGTERM) |

---

## Environment variables

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `BOT_TOKEN` | Yes | — | Bot token from @BotFather. |
| `ADMIN_IDS` | Yes | — | Telegram IDs of administrators, comma-separated. |
| `BOT_API_KEY` | Yes | — | Shared secret for the bot↔server internal API (the `X-API-Key` header). |
| `API_KEYS` | No | empty | Keys for the public `/api/v1` (for example, the Android widget), comma-separated. |
| `SERVER_URL` | No | `http://localhost:8000` | Base URL of the server for the bot client. |
| `TZ` | No | `Europe/Moscow` | Time zone for schedules, digests and parser jobs. |

Other parameters (`DATA_DIR`/`DB_DIR`/`LOG_DIR`, API address and port, etc.) are described in `.env.example`.

---

## Quick start

```bash
git clone https://github.com/smileyfaceskobochka/TimeSyncBot.git
cd TimeSyncBot
cp .env.example .env
```

Fill in `.env` (`BOT_TOKEN`, `ADMIN_IDS`, `BOT_API_KEY`), then start the server and the bot:

```bash
uv sync
uv run python server/main.py   # terminal 1: API, DB and parser
uv run python main.py          # terminal 2: Telegram bot
```

Or in one command with Docker Compose (one image, two roles — `APP_ROLE=server` and `APP_ROLE=bot`):

```bash
docker compose up -d --build
```

---

## Deployment

Production deployment runs through Docker Compose: the server and the bot are built from one image, the server owns the DB and the parser, and the bot talks to `/api/v1/internal` using `BOT_API_KEY`. Liveness is checked with `GET /api/health`; rollback uses the previous image tag. The step-by-step guide (building the archive, copying it to the server, health check, rollback, backups and a reverse-proxy template) is in [docs/DEPLOY.md](docs/DEPLOY.md).

---

## Tests

```bash
pip install -r requirements-dev.txt && pytest -q
```

---

## Documentation

- [API](docs/API.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Deployment](docs/DEPLOY.md)
- [Testing](docs/TESTING.md)

---

## Architecture

The project is split into a **server** (core) and a **bot client**. A detailed description of the processes, database tables, the request path and scheduler jobs is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

| Component | What it does | Entry point |
|---|---|---|
| `server/` | Owns the DB (SQLite), the VyatSU parser and the schedulers (parser at 06:50, synchronisation, maintenance). Serves the public REST `/api/v1` and the internal `/api/v1/internal` (bot client, `X-API-Key`) | `python server/main.py` |
| `tgbot/` | Telegram client: aiogram 3, routers, keyboards. Does not touch the DB or the parser directly — only through the HTTP gateway `tgbot/client/gateway.py` | `python main.py` |
| `core/` | Shared layer: SQLModel models, formatting services, unified configuration with the time zone | — |

---

## Project structure

```text
TimeSyncBot/
├── main.py                     # Bot client entrypoint: aiogram, gateway, notifications
├── pyproject.toml              # Project metadata and dependencies (PEP 621)
├── uv.lock                     # Pinned uv dependency versions
├── Dockerfile                  # One image, two roles (server / bot), python:3.11-slim + uv
├── docker-compose.yml          # timesync-server and timesync-bot services
├── .env.example                # Environment variable template
├── server/                     # ── Core server (owns the DB and the parser) ──
│   ├── main.py                 # Server entrypoint: FastAPI + schedulers
│   ├── scheduler.py            # APScheduler: parser 06:50, sync 05:00, maintenance, occupancy
│   ├── api/                    # REST API (FastAPI)
│   │   ├── server.py           # App factory, /api/v1 routers
│   │   ├── dependencies.py     # DI + X-API-Key verification for the internal API
│   │   ├── routers/
│   │   │   ├── system.py       # /health
│   │   │   ├── groups.py       # Group catalogue
│   │   │   ├── schedule.py     # Schedule (Android widget)
│   │   │   ├── teachers.py     # Teachers, schedule, curriculum
│   │   │   ├── occupancy.py    # Classroom occupancy
│   │   │   ├── meetings.py     # /api/v1/meetings/free-slots
│   │   │   └── internal.py     # /api/v1/internal — bot internal API (X-API-Key)
│   │   └── schemas.py          # Pydantic response schemas
│   ├── database/
│   │   └── repositories.py     # SQLModel repositories (only the server calls them)
│   └── services/parser/        # PDF/HTML download and parsing from the VyatSU site
├── core/                       # ── Shared layer (models, services, config) ──
│   ├── config.py               # TZ (zoneinfo), SERVER_URL, BOT_API_KEY, API_KEYS
│   ├── models.py               # SQLModel models (User, Lesson, GroupChat, UserSettings, ...)
│   └── services.py             # Schedule formatting, OccupancyService
└── tgbot/                      # ── Telegram client ──
    ├── client/
    │   └── gateway.py          # HTTP gateway to /api/v1/internal
    ├── notification_scheduler.py # Personal digests, chat posting, pre-lesson alerts
    ├── config.py               # Settings shim (re-exports core.config) + lesson time slots
    ├── database/
    │   ├── models.py           # Shim: re-exports core.models
    │   └── repositories.py     # Shim: re-exports the gateway classes
    ├── handlers/               # aiogram 3 event handlers
    │   ├── user.py             # Personal menu, registration, /meet, quick commands
    │   ├── schedule.py         # Schedule output, /schedule
    │   ├── group_chat.py       # Group chats and topics
    │   ├── teacher.py          # Teacher search, curriculum
    │   ├── free_rooms.py       # /free — classroom search
    │   ├── meetings.py         # Common windows (/meet) via the menu
    │   ├── favorites.py        # Favourite groups and teachers
    │   ├── settings.py         # Personal settings and electives
    │   ├── inline_mode.py      # Inline mode
    │   ├── feedback.py         # /feedback, /suggest
    │   └── admin*.py           # Admin commands and parser management
    ├── keyboards/              # Inline and Reply keyboards
    ├── services/services.py    # Shim: re-exports core.services
    └── states/                 # User FSM states
```

---

## Security and reliability

- **Server/client split**: the bot has no access to the DB or the parser — only through the internal API `/api/v1/internal`, protected by the shared secret `BOT_API_KEY` (the `X-API-Key` header).
- **Graceful shutdown**: `SIGTERM` and `SIGINT` are handled, stopping the schedulers and closing HTTP connections cleanly.
- **Data isolation**: the `data/` and `logs/` directories are kept in Docker Volumes and are not wiped on restart.
- **Self-recovery**: when the external VyatSU site is unavailable, the server starts on its local cache and keeps retrying in the background.
- **Time-zone awareness**: all schedules, digests and cron jobs run through `zoneinfo` (`TZ`).
- **Automatic DB migration**: SQLite tables are safely extended with new columns without losing existing user data.
