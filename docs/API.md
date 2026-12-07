# TimeSyncBot REST API

Read-only REST API for VyatSU schedules, teachers, classroom occupancy and
mutual free time between groups. The same process also exposes an internal,
API-key-guarded surface used by the Telegram bot.

- Service version: `1.1.0` (`core/version.py`)
- Base URL: `/api/v1`
- Content type: `application/json` for every response, including the parser
  log endpoint (its body is the log text as a JSON string, not `text/plain`)
- Interactive docs: `/api/v1/docs` (Swagger UI), `/api/v1/redoc`,
  `/api/v1/openapi.json`. These are generated from the application and are
  therefore not described by hand below.

The examples assume the server listens on `http://localhost:8000`, i.e.
`$BASE=http://localhost:8000/api/v1`.

## Authentication

| Surface | Header | Rule |
| --- | --- | --- |
| Public, `/api/v1/health` | `X-API-Key` | Not checked: the health route bypasses the key check and rate limiting entirely, with or without a key. |
| Public, all other routes | `X-API-Key` | Optional for access. When `API_KEYS` is configured, a supplied key that is neither in `API_KEYS` nor equal to `BOT_API_KEY` is rejected with `401 UNAUTHORIZED`. |
| Internal, `/api/v1/internal/*` | `X-API-Key` | Required and must equal `BOT_API_KEY`. Missing or wrong key: `401`. `BOT_API_KEY` unset: `503` (the internal API is disabled). |

`X-API-Key` is read case-insensitively as an HTTP header. The health route and
the generated documentation bypass the key check and rate limiting entirely.

## Rate limiting

Sliding one-minute window, counted per API key when one is supplied and per
client IP otherwise (`X-Forwarded-For` is honoured for the first hop).

| Client | Default limit | Setting |
| --- | --- | --- |
| Anonymous | 60 requests/minute | `API_RATE_LIMIT_PUBLIC` |
| Keyed | 300 requests/minute | `API_RATE_LIMIT_AUTH` |

Exceeding the quota returns `429` with a `Retry-After` header and the standard
error envelope (`code: RATE_LIMIT_EXCEEDED`, `details.retry_after_seconds`).

## Conventions

- Dates are `YYYY-MM-DD`. Public routes validate the query value and reject an
  invalid date with `400 HTTP_ERROR`. Internal routes (`/api/v1/internal/*`)
  do not guard `date.fromisoformat`: an unparsable `date`/`date_str` currently
  produces `500 INTERNAL_SERVER_ERROR` (a known gap, not a contract; send
  valid dates). A malformed request - wrong type, missing required query or
  out-of-bounds value - is rejected with `422 VALIDATION_ERROR`.
- Lesson pairs are integers `1..7`. The standard times are:
  `1` 08:20-09:50, `2` 10:00-11:30, `3` 11:45-13:15, `4` 14:00-15:30,
  `5` 15:45-17:15, `6` 17:20-18:50, `7` 18:55-20:25 (Europe/Moscow).
- Group and teacher names are passed as path segments or query values and must
  be percent-encoded when they contain non-ASCII characters or spaces. Example:
  `/api/v1/schedule/%D0%98%D0%92%D0%A2%D0%B1-1301-06-00?days=3`.
- When no `date` is given, "today" is the server's local date.
- Errors use one envelope. `details` is optional: it is present only for
  `VALIDATION_ERROR` (the Pydantic error list) and `RATE_LIMIT_EXCEEDED`
  (`retry_after_seconds`). `UNAUTHORIZED`, `HTTP_ERROR` and
  `INTERNAL_SERVER_ERROR` carry only `code` and `message`:

  ```json
  {
    "error": {
      "code": "HTTP_ERROR",
      "message": "Human-readable description"
    }
  }
  ```

  Known codes: `UNAUTHORIZED`, `RATE_LIMIT_EXCEEDED`, `VALIDATION_ERROR`,
  `HTTP_ERROR`, `INTERNAL_SERVER_ERROR`.

### `subgroup` normalisation

The database stores subgroup markers as zero-padded strings (`"01"`, `"02"`,
`"03"`) because that is how the university PDFs write them. The public
`LessonDTO.subgroup` is an optional integer:

- `"01"` -> `1`, `"02"` -> `2`, `"03"` -> `3` (leading zeros are dropped);
- a value that is not purely numeric, such as `"1 п/г"`, or an empty value
  -> `null` (the endpoint never fails because of an unexpected marker);
- a lesson that is not split into subgroups -> `null`.

Clients should treat `null` and `1` differently: `null` means the whole group
attends, `1`/`2`/`3` identify one subgroup. The internal teacher lesson payload
has no `subgroup` field at all.

### Electives are internal-only

Disciplines by choice ("electives") are a bot feature: they live in each user's
`settings_json` (`selected_electives`, `hidden_electives`) and are computed by
`GET /api/v1/internal/schedule/electives`. There is intentionally **no public
electives endpoint** and no per-user public endpoint; a companion app cannot
read or change elective selection. This is a product decision, not a missing
route.

---

## System

### `GET /api/v1/health`

Service and database probe. Never requires a key and is never rate limited.
Response model: `HealthResponse`.

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | string | `ok` when SQLite answered, otherwise `degraded` |
| `version` | string | Service version from `core.version` (`1.1.0`) |
| `timestamp` | string | Server-local ISO timestamp |
| `database_connected` | boolean | SQLite probe result |
| `tracked_groups_count` | integer | Rows in `tracked_groups` |
| `teachers_mapped` | boolean | Teacher curriculum mapping is loaded |
| `teachers_count` | integer | Number of mapped teachers (0 when not mapped) |

```bash
curl "$BASE/health"
```

Legacy aliases `GET /health` and `GET /api/health` return the same payload
outside the `/api/v1` prefix.

## Groups

Response model for both routes: `GroupSearchResponse`
(`query`, `results`, `count`).

### `GET /api/v1/groups`

List the group catalogue, or search tracked groups.

| Query param | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- |
| `q` | no | none | any string | Case-insensitive substring filter over tracked group names |

Without `q` the route returns every distinct `Lesson.group_name` in the lesson
database (the full catalogue). With `q` it instead searches `TrackedGroup`
names - a smaller, curated set - by case-insensitive substring. `query` in the
response is `null` for the catalogue listing.

```bash
curl "$BASE/groups?q=%D0%98%D0%92%D0%A2"
```

### `GET /api/v1/groups/search`

Dedicated search route with a mandatory query.

| Query param | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- |
| `q` | yes | - | `min_length=1` | Case-insensitive substring filter over tracked group names |

```bash
curl "$BASE/groups/search?q=%D0%98%D0%9D%D0%91"
```

## Schedule

### `GET /api/v1/schedule/{group_name}`

Schedule for one group over a window of days. The group name is resolved
against known tracked groups (exact, case-insensitive, then prefix); an
unresolvable name is echoed back and normally yields an empty schedule.
Response model: `ScheduleResponse`.

| Parameter | In | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- | --- |
| `group_name` | path | yes | - | non-empty | Academic group, e.g. `ИВТб-1301-06-00` |
| `date` | query | no | today | `YYYY-MM-DD` | First day of the window |
| `days` | query | no | `7` | `1..14` | Number of consecutive days |

Response: `group`, `start_date`, `days`, and `schedule` - one entry per day with
`date`, `predicted`, and `lessons`. Each lesson has `pair_number`, `start_time`,
`end_time`, `subject`, `class_type`, `teacher`, `building`, `room`, `subgroup`.
`predicted: true` marks days reconstructed from the previous 14-day cycle
because no official data exists for that date.

```bash
curl "$BASE/schedule/%D0%98%D0%92%D0%A2%D0%B1-1301-06-00?days=3"
curl "$BASE/schedule/%D0%98%D0%92%D0%A2%D0%B1-1301-06-00?date=2026-12-08&days=7"
```

## Teachers

Search response model for both search routes: `TeacherSearchResponse`
(`query`, `results`, `count`).

### `GET /api/v1/teachers`

List every mapped teacher, or filter by substring.

| Query param | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- |
| `q` | no | none | any string | Surname or full-name substring |

```bash
curl "$BASE/teachers?q=%D0%9B%D0%B8%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B0"
```

### `GET /api/v1/teachers/search`

Mandatory search variant.

| Query param | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- |
| `q` | yes | - | `min_length=1` | Surname or full-name substring |

```bash
curl "$BASE/teachers/search?q=%D0%94%D0%BE%D0%BB%D0%B6%D0%B5%D0%BD%D0%BA%D0%BE%D0%B2%D0%B0"
```

### `GET /api/v1/teachers/{teacher_name}/schedule`

Actual lessons for a teacher. The name is canonicalised (exact, then
case-insensitive, then prefix match). Response model:
`TeacherScheduleResponse`.

| Parameter | In | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- | --- |
| `teacher_name` | path | yes | - | non-empty | Full name, e.g. `Ливанова А.К.` |
| `date` | query | no | today | `YYYY-MM-DD` | First day |
| `days` | query | no | `1` | `1..7` | Number of days |

Response: `teacher`, `department`, `start_date`, `days`, `schedule` (per-day
`date` and `lessons`). Teacher lessons have `date`, `pair_number`,
`start_time`, `end_time`, `subject`, `class_type`, `building`, `room`,
`group_name`; there is no `subgroup` field.

```bash
curl "$BASE/teachers/%D0%9B%D0%B8%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B0%20%D0%90.%D0%9A./schedule?days=3"
```

### `GET /api/v1/teachers/{teacher_name}/curriculum`

Curriculum (study-plan) documents for a teacher. Response model:
`TeacherCurriculumResponse`.

| Parameter | In | Required | Meaning |
| --- | --- | --- | --- |
| `teacher_name` | path | yes | Full name or unique prefix |

Response: `teacher`, `department`, `curriculum` (list of `html_url`,
`xml_url`, `department`), `count`.

```bash
curl "$BASE/teachers/%D0%9B%D0%B8%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B0%20%D0%90.%D0%9A./curriculum"
```

## Occupancy

### `GET /api/v1/occupancy/buildings`

Buildings that have occupancy records. Response model: `BuildingsResponse`
(`buildings`, `count`), sorted numerically where possible.

```bash
curl "$BASE/occupancy/buildings"
```

### `GET /api/v1/occupancy/available-pairs`

Pair numbers that have at least one free room in a building on a date.
Response model: `AvailablePairsResponse` (`building`, `date`,
`available_pairs`).

| Query param | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- |
| `building` | yes | - | non-empty | Building number, e.g. `1`, `14` |
| `date` | no | today | `YYYY-MM-DD` | Target date |

```bash
curl "$BASE/occupancy/available-pairs?building=1&date=2026-12-08"
```

### `GET /api/v1/occupancy/free-rooms`

Free classrooms in a building for one pair. Response model:
`FreeRoomsResponse` (`building`, `date`, `pair_number`, `time`, `free_rooms`,
`count`).

| Query param | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- |
| `building` | yes | - | non-empty | Building number |
| `pair` | yes | - | `1..7` | Lesson pair index |
| `date` | no | today | `YYYY-MM-DD` | Target date |

```bash
curl "$BASE/occupancy/free-rooms?building=1&pair=2&date=2026-12-08"
```

## Meetings

### `GET /api/v1/meetings/free-slots`

Pairs where none of the supplied groups has a lesson. Group names are resolved
to canonical names before comparison. Response model:
`CommonFreeSlotsResponse`.

| Query param | Required | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- |
| `groups` | yes | - | at least 2 comma-separated names | Groups to compare |
| `date` | no | today | `YYYY-MM-DD` | Target date |

Response: `date`, `groups` (as supplied), `occupied_pairs`, `free_pairs`
(list of `{pair_number, time}`), `has_common_slots`.

Errors: `400` when fewer than two non-empty group names are supplied or the date
cannot be parsed.

```bash
curl "$BASE/meetings/free-slots?groups=%D0%98%D0%9D%D0%91%D0%B1-1301-02-00,%D0%98%D0%9D%D0%91%D0%B1-1302-02-00&date=2026-12-08"
```

---

## Internal API

Everything under `/api/v1/internal` is the bot-to-server contract. Every request
needs `X-API-Key: $BOT_API_KEY`; the examples set it once:

```bash
KEY="$BOT_API_KEY"
```

The internal routes are deliberately not response-model typed: they return the
repository payloads directly (often plain lists/dicts, `{"ok": true}` for
mutations, or `null` for a missing row). Field names below are the actual JSON
keys.

### Users

| Method | Path | Parameters | Response |
| --- | --- | --- | --- |
| GET | `/api/v1/internal/users` | none | array of users (every row, including users without a group) |
| GET | `/api/v1/internal/users/with-group` | none | array of users whose `group_name` is set and non-empty |
| GET | `/api/v1/internal/users/by-group/{group_name}` | path `group_name` | array of users in that group |
| GET | `/api/v1/internal/users/{telegram_id}` | path `telegram_id` (integer) | user object or `null` |
| POST | `/api/v1/internal/users/{telegram_id}` | path `telegram_id`, body `User` | `{"ok": true}` |
| POST | `/api/v1/internal/users/{telegram_id}/settings/{field}` | path `telegram_id`, path `field`, query `value` (boolean) | `{"ok": true}` |
| GET | `/api/v1/internal/bot-settings` | none | object of bot setting key/value strings |
| POST | `/api/v1/internal/bot-settings/{key}` | path `key`, body `{"value": ...}` | `{"ok": true}` |

A user object has `telegram_id`, `username`, `full_name`, `group_name`, `role`,
`curator_group`, `settings_json`, `favorites_json`, `favorite_teachers_json`.
The three `*_json` fields are JSON-encoded strings, not nested objects.

`POST /users/{telegram_id}` takes the user fields in the body; the path
`telegram_id` always wins over a `telegram_id` in the body. `field` must be a
`UserSettings` boolean (`show_teachers`, `show_building`, `show_windows`,
`notify_daily`, `notify_before_lesson`); `value` is passed as a query parameter.
`POST /bot-settings/{key}` stores `str(body.get("value") or "")`, so an
absent, `false`, `0`, `""` or otherwise falsy value is stored as an empty
string; other values are stored via `str()`.

```bash
curl -H "X-API-Key: $KEY" "$BASE/internal/users"
curl -H "X-API-Key: $KEY" "$BASE/internal/users/with-group"
curl -H "X-API-Key: $KEY" "$BASE/internal/users/by-group/%D0%98%D0%92%D0%A2%D0%B1-1301-06-00"
curl -H "X-API-Key: $KEY" "$BASE/internal/users/123456789"
curl -X POST -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
     -d '{"username":"student","full_name":"Иван","group_name":"ИВТб-1301-06-00"}' \
     "$BASE/internal/users/123456789"
curl -X POST -H "X-API-Key: $KEY" \
     "$BASE/internal/users/123456789/settings/show_teachers?value=true"
curl -H "X-API-Key: $KEY" "$BASE/internal/bot-settings"
curl -X POST -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
     -d '{"value":"1"}' "$BASE/internal/bot-settings/maintenance_mode"
```

### Schedule

| Method | Path | Parameters | Response |
| --- | --- | --- | --- |
| GET | `/api/v1/internal/schedule/day` | query `group` (required), query `date` (required, `YYYY-MM-DD`) | `{"lessons": [...], "is_predicted": bool}` |
| GET | `/api/v1/internal/schedule/groups` | query `groups` (required, comma-separated), query `date` (required) | array of lesson objects for all groups on that date |
| GET | `/api/v1/internal/schedule/groups/all` | none | array of group names |
| GET | `/api/v1/internal/schedule/electives` | query `group` (required) | array of elective blocks; each block is an array of subject names |
| GET | `/api/v1/internal/schedule/groups/{group_name}/has-lessons` | path `group_name` | boolean |
| GET | `/api/v1/internal/schedule/search/groups` | query `q` (required) | array of matching group names (max 100) |
| GET | `/api/v1/internal/schedule/search/tracked-groups` | query `q` (required) | array of matching tracked group names (max 100) |
| GET | `/api/v1/internal/schedule/search/teachers` | query `q` (required) | array of matching teacher names |
| GET | `/api/v1/internal/schedule/tracked-groups/count` | none | integer |
| POST | `/api/v1/internal/schedule/tracked-groups/{group_name}` | path `group_name`, body `{"is_tracked": bool}` (default `true`) | `{"ok": true}` |
| GET | `/api/v1/internal/schedule/resolve-group` | query `q` (required) | canonical group name string |

Lesson objects use the database field names: `id`, `group_name`, `date`,
`pair_number`, `start_time`, `end_time`, `subject`, `class_type`, `teacher`,
`building`, `room`, `subgroup`, `raw_info`. Here `subgroup` is the raw string
from the database (`"01"`, `"02"`, ...), unlike the public DTO; see
[`subgroup` normalisation](#subgroup-normalisation).

Electives are internal-only by design. The response is a list of blocks built
from pairs where several subjects share one slot; each block lists the subjects
the user may choose between. A subject set must appear in at least two slots to
count as a block, and only lessons from the last 14 days are considered before
falling back to the whole database.

```bash
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/schedule/day?group=%D0%98%D0%92%D0%A2%D0%B1-1301-06-00&date=2026-12-08"
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/schedule/groups?groups=%D0%98%D0%92%D0%A2%D0%B1-1301-06-00,%D0%98%D0%92%D0%A2%D0%B1-1302-06-00&date=2026-12-08"
curl -H "X-API-Key: $KEY" "$BASE/internal/schedule/groups/all"
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/schedule/electives?group=%D0%98%D0%92%D0%A2%D0%B1-1301-06-00"
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/schedule/groups/%D0%98%D0%92%D0%A2%D0%B1-1301-06-00/has-lessons"
curl -H "X-API-Key: $KEY" "$BASE/internal/schedule/search/groups?q=%D0%98%D0%92%D0%A2"
curl -H "X-API-Key: $KEY" "$BASE/internal/schedule/search/tracked-groups?q=%D0%98%D0%92%D0%A2"
curl -H "X-API-Key: $KEY" "$BASE/internal/schedule/search/teachers?q=%D0%9B%D0%B8%D0%B2"
curl -H "X-API-Key: $KEY" "$BASE/internal/schedule/tracked-groups/count"
curl -X POST -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"is_tracked":true}' \
  "$BASE/internal/schedule/tracked-groups/%D0%98%D0%92%D0%A2%D0%B1-1301-06-00"
curl -H "X-API-Key: $KEY" "$BASE/internal/schedule/resolve-group?q=%D0%B8%D0%B2%D1%82%D0%B1"
```

### Teachers

| Method | Path | Parameters | Response |
| --- | --- | --- | --- |
| GET | `/api/v1/internal/teachers/search` | query `q` (required) | array of matching teacher names |
| GET | `/api/v1/internal/teachers/{teacher_name}/schedule` | path `teacher_name`, optional query `date` | `{"lessons": [...], "report": object or null, "departments": [...]}` |
| GET | `/api/v1/internal/teachers/{teacher_name}/departments` | path `teacher_name` | `{"departments": [...]}` |
| GET | `/api/v1/internal/teachers/{teacher_name}/report` | path `teacher_name`, optional query `date` | report object or `null` |
| GET | `/api/v1/internal/teachers/{teacher_name}/curriculum` | path `teacher_name` | array of curriculum records |
| GET | `/api/v1/internal/teachers/{teacher_name}/lessons` | path `teacher_name`, optional query `date` | array of lesson objects |

When `date` is omitted, both the schedule and the report use today. Teacher
lessons are dictionaries with `date`, `pair_number`, `start_time`, `end_time`,
`subject`, `class_type`, `building`, `room`, `group_name` (no `subgroup`).
Curriculum records contain `html_url`, `xml_url`, `department`, `period`,
`start_date`, `end_date`, `last_updated`; the report is the curriculum record
whose period covers the requested date, falling back to the first record per
department.

```bash
curl -H "X-API-Key: $KEY" "$BASE/internal/teachers/search?q=%D0%9B%D0%B8%D0%B2"
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/teachers/%D0%9B%D0%B8%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B0%20%D0%90.%D0%9A./schedule?date=2026-12-08"
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/teachers/%D0%9B%D0%B8%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B0%20%D0%90.%D0%9A./departments"
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/teachers/%D0%9B%D0%B8%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B0%20%D0%90.%D0%9A./report?date=2026-12-08"
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/teachers/%D0%9B%D0%B8%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B0%20%D0%90.%D0%9A./curriculum"
curl -H "X-API-Key: $KEY" \
  "$BASE/internal/teachers/%D0%9B%D0%B8%D0%B2%D0%B0%D0%BD%D0%BE%D0%B2%D0%B0%20%D0%90.%D0%9A./lessons?date=2026-12-08"
```

### Occupancy

| Method | Path | Parameters | Response |
| --- | --- | --- | --- |
| GET | `/api/v1/internal/occupancy/buildings` | none | array of building numbers |
| GET | `/api/v1/internal/occupancy/rooms` | optional query `building` | array of rooms; without `building`, names are `"<building>-<room>"` |
| GET | `/api/v1/internal/occupancy/occupied` | query `date_str` (required), query `pair` (required integer), optional query `building` | array of occupied rooms |
| GET | `/api/v1/internal/occupancy/pairs` | query `date_str` (required), query `building` (required) | array of pair numbers with free rooms |

Note that these two routes use the literal query name `date_str`, not `date`.

```bash
curl -H "X-API-Key: $KEY" "$BASE/internal/occupancy/buildings"
curl -H "X-API-Key: $KEY" "$BASE/internal/occupancy/rooms?building=1"
curl -H "X-API-Key: $KEY" "$BASE/internal/occupancy/occupied?date_str=2026-12-08&pair=2&building=1"
curl -H "X-API-Key: $KEY" "$BASE/internal/occupancy/pairs?date_str=2026-12-08&building=1"
```

### Analytics

### `POST /api/v1/internal/analytics/log`

Append an action to the analytics log. Body: `{"user_id": 123, "action":
"open_schedule", "details": "..."}`; `user_id` defaults to `0`, `action` to
`""`, and `details` is stored as-is (nullable). Response: `{"ok": true}`.

```bash
curl -X POST -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"user_id":123,"action":"open_schedule","details":"week"}' \
  "$BASE/internal/analytics/log"
```

### Group chats

| Method | Path | Parameters | Response |
| --- | --- | --- | --- |
| GET | `/api/v1/internal/group-chats/for-time` | query `time` (required, `HH:MM`) | array of chats with `auto_post` enabled at that time |
| GET | `/api/v1/internal/group-chats/active` | none | array of all active (auto-posting) chats |
| GET | `/api/v1/internal/group-chats/{chat_id}` | path `chat_id` (integer) | chat object or `null` |
| POST | `/api/v1/internal/group-chats/{chat_id}` | path `chat_id`, body `GroupChat` | `{"ok": true}` |
| DELETE | `/api/v1/internal/group-chats/{chat_id}` | path `chat_id` | `{"ok": true}` |

Chat fields: `chat_id`, `title`, `group_name` (required), `auto_post` (default
`true`), `post_time` (default `07:00`), `post_target` (`today` or `tomorrow`),
`pin_message` (default `false`), `topic_id`, `pin_replies` (default `false`),
`created_at`, `updated_at`. The path `chat_id` overrides any value in the body.

```bash
curl -H "X-API-Key: $KEY" "$BASE/internal/group-chats/for-time?time=07:30"
curl -H "X-API-Key: $KEY" "$BASE/internal/group-chats/active"
curl -H "X-API-Key: $KEY" "$BASE/internal/group-chats/-1001234567890"
curl -X POST -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"title":"ИВТб-1301","group_name":"ИВТб-1301-06-00","auto_post":true,"post_time":"07:30"}' \
  "$BASE/internal/group-chats/-1001234567890"
curl -X DELETE -H "X-API-Key: $KEY" "$BASE/internal/group-chats/-1001234567890"
```

### Parser

| Method | Path | Parameters | Response |
| --- | --- | --- | --- |
| GET | `/api/v1/internal/parser/status` | none | `{"running": false, "last_run": null, "last_status": "never", "stats": {...}}` |
| POST | `/api/v1/internal/parser/run` | none | `{"ok": true}` after a full parser run |
| POST | `/api/v1/internal/parser/run-groups` | body `{"groups": ["ИВТб", ...]}` | `{"ok": true}`, or `{"ok": false, "error": "no groups provided"}` |
| POST | `/api/v1/internal/parser/sync-groups` | none | `{"ok": bool}` |
| GET | `/api/v1/internal/parser/logs` | optional query `tail` (integer, default `20`) | log tail as a JSON string (`application/json`); empty string when the file is absent |

```bash
curl -H "X-API-Key: $KEY" "$BASE/internal/parser/status"
curl -X POST -H "X-API-Key: $KEY" "$BASE/internal/parser/run"
curl -X POST -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"groups":["ИВТб"]}' "$BASE/internal/parser/run-groups"
curl -X POST -H "X-API-Key: $KEY" "$BASE/internal/parser/sync-groups"
curl -H "X-API-Key: $KEY" "$BASE/internal/parser/logs?tail=50"
```
