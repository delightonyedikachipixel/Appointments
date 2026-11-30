# HABS — Hospital Appointment Booking System (backend)

Multi-hospital appointment booking API built with Django, Django REST Framework and PostgreSQL.
Hospitals apply, the platform owner (super admin) approves them and issues a unique hospital code,
hospital admins register their own doctors, receptionists and schedules, and patients book slots.

## Roles

| Role | What they do |
| --- | --- |
| Super admin | Approves, suspends and reactivates hospitals, creates each hospital's first admin, reads the global audit log |
| Hospital admin | Manages departments, doctors, receptionists, schedules, time off, staff accounts, reports and the hospital audit log |
| Receptionist | Books walk-in and phone visits, registers walk-in patients, checks patients in, reschedules and cancels |
| Doctor | Views own appointments and schedule, completes visits, marks no-shows |
| Patient | Registers, finds a hospital by code, books, reschedules and cancels online |

Every hospital-owned record is filtered by the signed-in user's hospital, so hospitals never see each other's data.

## Quick start (local)

```bash
cp .env.example .env
uv sync
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

Set `SECRET_KEY` and `DATABASE_URL` in `.env` first. Generate a key with:

```bash
uv run python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Put the key in single quotes in `.env` because it can contain `#` and `$`.

## Tests

```bash
uv run python manage.py test core
```

The suite has 197 tests covering booking rules, tenant isolation, roles, SMS, scheduling, reports, the daily job,
throttling and the admin site. The test runner needs a database user that may create databases. For a quick
run without Postgres: `DATABASE_URL=sqlite:///test.sqlite3 uv run python manage.py test core`.

## Deploy with Docker

```bash
cp .env.example .env
```

Edit `.env`: set `SECRET_KEY`, `POSTGRES_PASSWORD`, `ALLOWED_HOSTS` (your domain), `CORS_ALLOWED_ORIGINS` and `FRONTEND_URL`.
Then:

```bash
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```

Three services start: `database` (Postgres 16 with a persistent volume), `web` (gunicorn, runs migrations on start)
and `scheduler` (runs the daily job hourly). Put a reverse proxy that terminates HTTPS (Caddy, Nginx, your platform's
load balancer) in front of `web`, then set `USE_HTTPS=True` so Django redirects to HTTPS, sets secure cookies and HSTS,
and trusts `X-Forwarded-Proto`. Add your site origin to `CSRF_TRUSTED_ORIGINS` (for example `https://api.example.com`).

Platforms that build from a Dockerfile (Render, Railway, Fly.io) work the same way: set the variables below,
provide `DATABASE_URL` from the platform's Postgres, and run `python manage.py daily_jobs` hourly as a cron job.

Verify a running deployment end to end:

```bash
SMOKE_BASE_URL=https://api.example.com \
SMOKE_SUPER_ADMIN_EMAIL=you@example.com \
SMOKE_SUPER_ADMIN_PASSWORD='your-password' \
uv run python scripts/smoke_test.py
```

The smoke test creates a clearly named test hospital, so run it against a staging copy when possible.

## Environment variables

| Variable | Required | Purpose |
| --- | --- | --- |
| `SECRET_KEY` | yes | Django signing key |
| `DATABASE_URL` | yes | For example `postgres://user:password@host:5432/dbname` |
| `DEBUG` | no | `True` only in development. Enables the browsable API |
| `USE_HTTPS` | no | `True` behind an HTTPS proxy |
| `ALLOWED_HOSTS` | yes in production | Comma-separated hostnames |
| `CSRF_TRUSTED_ORIGINS` | with HTTPS | Comma-separated origins, including `https://` |
| `CORS_ALLOWED_ORIGINS` | yes for a web frontend | Comma-separated frontend origins |
| `FRONTEND_URL` | yes | Base URL used in invitation and password-reset links |
| `TIME_ZONE` | no | Defaults to `Africa/Lagos` |
| `SMS_BACKEND` | no | `console` prints messages, `termii` sends them |
| `TERMII_API_KEY`, `TERMII_SENDER_ID`, `TERMII_CHANNEL`, `TERMII_BASE_URL` | with `termii` | Use the base URL shown in your Termii dashboard. Ask Termii whether `dnd` is needed to reach numbers on Do-Not-Disturb |
| `POSTGRES_PASSWORD` | with Docker Compose | Database password |
| `WEB_CONCURRENCY` | no | Gunicorn workers, default 3 |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | no | Token lifetimes, default 30 minutes and 7 days |
| `THROTTLE_ANON`, `THROTTLE_USER`, `THROTTLE_PUBLIC_SIGNUP`, `THROTTLE_LOGIN` | no | Rate limits such as `20/min` |

## SMS

Messages are sent for booking, rescheduling and cancellation, doctor time off or deactivation, next-day reminders,
and invitation or password-reset links. With `SMS_BACKEND=console` they are printed to the server log, which is
enough for development. Termii sender IDs need approval before real delivery works.

`python manage.py daily_jobs` sends reminders for tomorrow's bookings (only between 16:00 and 20:00 local time unless
`--ignore-window` is passed; each appointment is reminded once) and marks past booked appointments as no-shows.

## API overview

All routes live under `/api/`. Lists are paginated (`page`, `page_size`). Authenticate with
`Authorization: Bearer <access token>`.

| Area | Routes |
| --- | --- |
| Auth | `POST auth/login/`, `auth/refresh/`, `auth/logout/`, `auth/register/`, `auth/forgot-password/`, `auth/set-password/`, `GET auth/me/` |
| Hospitals (super admin) | `GET/POST hospitals/`, `POST hospitals/{id}/approve/`, `suspend/`, `reactivate/`, `create-admin/` |
| Public lookup | `GET lookup/?code=HSP-XXXXXX`, `GET lookup/?q=name`, `GET health/` |
| Hospital admin | `departments/`, `doctors/`, `receptionists/`, `staff/` (+ `{id}/deactivate/`, `reactivate/`), `schedules/`, `time-off/`, `reports/appointments/`, `audit-logs/` |
| Doctor | `GET my/schedule/`, `POST appointments/{id}/complete/` |
| Front desk | `patients/` (search with `?phone=` or `?q=`, register walk-ins), `POST appointments/{id}/check-in/` |
| Booking | `GET slots/?doctor=&date=`, `appointments/` (filters `date`, `doctor`, `status`), `POST appointments/{id}/cancel/`, `reschedule/`, `no-show/` |

Creating staff accepts either a `password`, or a `phone` so the person receives a link to set their own password.
With `DEBUG=True` the link is also returned as `invite_link` to make development easy.

## Upgrading an existing development database

This version keeps your original `core.0001_initial` migration and adds `0002`. Run `uv run python manage.py migrate`.
Existing users and data are kept. Old Basic-auth `curl -u` calls no longer work: log in at `POST /api/auth/login/`
and send the `access` token as a Bearer token.
