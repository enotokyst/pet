@echo off
setlocal
cd /d "%~dp0"

if not exist ".env" (
    echo [INFO] File .env not found.
    echo [INFO] Creating .env from .env.postgres.example ...
    copy /Y ".env.postgres.example" ".env" >nul
    echo.
    echo Edit .env and set PG_ADMIN_PASSWORD, APP_DB_PASSWORD and ADMIN_PASSWORD.
    echo Then run init_postgres.bat again.
    pause
    exit /b 1
)

python scripts\init_postgres.py
if errorlevel 1 (
    echo.
    echo PostgreSQL initialization failed. Check .env and PostgreSQL service.
    pause
    exit /b 1
)

echo.
echo PostgreSQL initialization completed successfully.
pause
