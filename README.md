# Richams Task Manager

Internal company task manager for tracking PO-referenced tasks, self-managed work, delegated assignments, completion approvals, and full task audit history.

## Stack

- **Backend**: Python 3.12, Django 5.2 LTS, PostgreSQL, `psycopg[binary]` (psycopg 3), `django-environ`, `whitenoise`, `gunicorn`, `django-htmx`, `django-axes`, `django-ratelimit`
- **Frontend**: Django templates, HTMX 2.0.4, Bootstrap 5.3.3, Tom Select 2.3.1 (all vendored under `static/vendor/`; no CDN, no Node/npm, no build step)
- **Testing**: `pytest`, `pytest-django`

## Local Setup (Windows PowerShell)

1. Clone the repository and enter the project folder:
   ```powershell
   git clone https://github.com/anushkamaurya156/Richams-task.git
   cd Richams-task
   ```

2. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install dependencies (use `requirements-dev.txt` for local dev & tests, or `requirements.txt` for runtime only):
   ```powershell
   pip install -r requirements-dev.txt
   ```

4. Create `.env` from `.env.example` and configure `SECRET_KEY` and `DATABASE_URL`:
   ```powershell
   Copy-Item .env.example .env
   ```

5. Run database migrations:
   ```powershell
   python manage.py migrate
   ```

6. Create an initial admin (staff) account:
   ```powershell
   python manage.py createsuperuser
   ```

7. Start the development server:
   ```powershell
   python manage.py runserver
   ```

## Running Tests

`pytest.ini` points `DJANGO_SETTINGS_MODULE` to `config.settings_test` (which uses `MD5PasswordHasher` for fast test runs while `manage.py`, `wsgi.py`, and `asgi.py` continue to use `config.settings`).

```powershell
python manage.py check
pytest
```

## Seeding Demo Data

When `DEBUG=True`, you can populate demo users (`alice@demo.local` [staff], `bob@demo.local`, `carol@demo.local`, `dave@demo.local`, password `Demo@12345`) and relative-date tasks:

```powershell
python manage.py seed_demo
```

Pass `--reset` to wipe existing `@demo.local` demo data and re-seed cleanly:

```powershell
python manage.py seed_demo --reset
```

## Project Structure

```text
config/                 # settings.py, settings_test.py, urls.py, wsgi.py, asgi.py
accounts/               # Custom User, ApprovedEmail, auth, invite registration, admin panel
tasks/                  # Task, TaskHistory, services.py, selectors.py, permissions.py, forms.py, views.py
  management/commands/  # seed_demo command
  templatetags/         # task_extras.py (history formatting)
  tests/                # pytest test suite
core/                   # Home redirect and /healthz/
templates/              # base.html, error pages (403, 403_csrf, 404, 500), app templates
static/                 # css/app.css, js/, vendor/, favicon.svg
requirements.txt        # Pinned runtime dependencies
requirements-dev.txt    # Runtime dependencies + pytest/pytest-django
```

## Architecture & Product Decisions (D1–D13)

- **D1**: At least one of Assignee or Assigned By must be Self (the logged-in user) when creating or editing a task.
- **D2**: View membership: Dashboard shows all tasks (read-only); My Work shows `assignee=U` and `assigner in (U, manual)`; Assigned to Me shows `assignee=U` and `assigner=other registered user`; Assigned by Me shows `assigner=U` and `assignee != U`.
- **D3**: Permissions (`tasks/permissions.py`): `can_manage` (edit/delete) belongs to the assigner, or the assignee when assigner is manual; staff/admin has no special task powers.
- **D4**: Direct completion is allowed only on My Work tasks and tasks assigned by Self to a manual assignee. Delegated tasks to another registered user require a completion request and assigner approval/rejection.
- **D5**: Edit rules: `end_date >= today` is enforced on create or when `end_date` is changed; `start_date <= end_date` always; completed tasks remain editable; changing the assignee while a completion request is awaiting cancels the request.
- **D6**: Date-window filters match tasks overlapping `[date_from, date_to]` (`task.start_date <= date_to AND task.end_date >= date_from`, with either bound optional).
- **D7**: KPIs reflect applied filters and ignore the search box.
- **D8**: No email sending; admins approve emails and issue one-time invite codes (and one-time temporary passwords on reset).
- **D9**: Deadline Status (`Upcoming`, `Near Deadline`, `Delayed`, `On Time`) has its own column immediately after Task Status; Task Status shows the status badge, `Awaiting Approval` badge when awaiting, and `Completed on <date>` when completed.
- **D10**: Default sort is `end_date` ascending, then newest first (`-created_at`, `-id`); pagination is 25 tasks per page.
- **D11**: UI is built with Bootstrap 5.3.3, HTMX 2.0.4, and Tom Select 2.3.1 vendored locally.
- **D12**: Tasks are hard-deleted, while `TaskHistory` stores `task_id` as a plain integer so audit history is retained after deletion.
- **D13**: Deactivating a user blocks login and removes them from active-user filter dropdowns, without reassigning or deleting their existing tasks.

## Known Limitations

- No soft delete and no UI screen to browse history of deleted tasks (`TaskHistory` rows are retained in the database).
- Tasks belonging to a deactivated user remain assigned to that user as-is.
- Rate limiting (`django-ratelimit`) is per-process in the default cache configuration.
- No `Content-Security-Policy` header is configured.
- Single fixed timezone (`Asia/Kolkata`).

## Portable Deployment (Railway & Other Hosts)

The application is configured for portable deployment via `Procfile`, `WhiteNoise`, `Gunicorn`, and standard environment variables (`DATABASE_URL` for PostgreSQL).

### Required Production Environment Variables

- `SECRET_KEY`: Long random secret key (50+ characters).
- `DEBUG=False`
- `ALLOWED_HOSTS`: Comma-separated domain(s), e.g. `your-app.up.railway.app`.
- `CSRF_TRUSTED_ORIGINS`: Comma-separated origins with scheme, e.g. `https://your-app.up.railway.app`.
- `DATABASE_URL`: PostgreSQL connection string (e.g. Railway's `${{Postgres.DATABASE_URL}}`).
- `SECURE_SSL_REDIRECT=True` (`/healthz/` is exempted for platform health checks).
- `SECURE_HSTS_SECONDS=0` (keep `0` on initial deploy; increase after HTTPS is verified).
- `TRUST_PROXY_SSL_HEADER=True` (required behind Railway or any TLS-terminating reverse proxy).

### Startup & Initial Admin

`Procfile` runs migrations, collects static files for WhiteNoise, and starts Gunicorn:

```text
web: python manage.py migrate --noinput && python manage.py collectstatic --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 --timeout 60
```

Create your admin account once against the production database (do **not** run `seed_demo` in production):

```bash
python manage.py createsuperuser
```

## Database Backup & Migration Portability

All migrations are committed in Git and the application uses standard PostgreSQL with no provider-specific database extensions. The application has no user-uploaded media files, so only the PostgreSQL database needs to be migrated when moving hosts.

### 1. Export Database (`pg_dump`)

```powershell
pg_dump --dbname="$env:DATABASE_URL" --format=custom --no-owner --no-acl --file="richams_backup_$(Get-Date -Format yyyy-MM-dd).dump"
```

Verify the backup table of contents:

```powershell
pg_restore --list richams_backup_2026-12-01.dump
```

### 2. Restore on a New PostgreSQL Server (`pg_restore`)

Provision a new PostgreSQL database on the target host and restore the dump:

```powershell
pg_restore --dbname="$env:NEW_DATABASE_URL" --clean --if-exists --no-owner --no-acl richams_backup_2026-12-01.dump
```

### 3. Reconnect Django on the New Host

1. Deploy the Git repository to the new host.
2. Set `DATABASE_URL` to the new PostgreSQL connection string, plus `SECRET_KEY`, `DEBUG=False`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, and `TRUST_PROXY_SSL_HEADER`.
3. Run `python manage.py migrate --check` (or `migrate --noinput`) and `python manage.py check --deploy`.

