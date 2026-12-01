# Richams Task Manager

Internal company task manager built with Django 5.2 LTS, HTMX, Bootstrap 5, and PostgreSQL.

## Local Setup (Windows PowerShell)

1. Activate the virtual environment:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```

2. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```

3. Create `.env` from `.env.example` and update `SECRET_KEY` and `DATABASE_URL`:
   ```powershell
   Copy-Item .env.example .env
   ```

4. Run database migrations:
   ```powershell
   python manage.py migrate
   ```

5. Run checks and tests:
   ```powershell
   python manage.py check
   pytest
   ```

6. Start the development server:
   ```powershell
   python manage.py runserver
   ```
