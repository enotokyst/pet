# Переход с PresentAI v4 (Flask) на v5 (FastAPI)

## База данных

Схема данных v5 сохранена совместимой с v4. Если PostgreSQL уже был создан через `scripts/init_postgres.py` из v4, удалять базу и выполнять `--reset` не нужно.

Перенесите в новый `.env` прежние значения:

```env
DATABASE_URL=postgresql+psycopg://...
ADMIN_EMAIL=...
ADMIN_PASSWORD=...
```

Добавьте настройки FastAPI:

```env
SESSION_SECRET=новый-длинный-секрет
WEB_WORKERS=4
DB_POOL_SIZE=5
DB_MAX_OVERFLOW=5
AUTO_CREATE_TABLES=0
```

## Пароли пользователей

v5 умеет проверять scrypt и PBKDF2-хэши, которые использовались Werkzeug в предыдущей Flask-версии. Существующих пользователей не требуется заставлять менять пароль только из-за миграции backend.

## Файлы

Если в v4 уже есть пользовательские файлы, перенесите содержимое каталогов:

- `uploads/`
- `generated/`

Пути к этим файлам хранятся в БД, поэтому при переносе рекомендуется сохранить такую же структуру проекта.

## Запуск

Вместо Flask:

```text
python run.py
```

запускает Uvicorn/FastAPI на порту `8000`.

Для production:

```text
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
```
