# PresentAI

[![CI](https://github.com/enotokyst/pet/actions/workflows/ci.yml/badge.svg)](https://github.com/enotokyst/pet/actions/workflows/ci.yml)

Генератор презентаций из текста и DOCX с послойным редактором слайдов и экспортом PPTX.

## Stack

Python 3.13, FastAPI, SQLAlchemy async, PostgreSQL 18, Jinja2, python-pptx. Тестирование: pytest, Playwright, Allure, Locust. Сборка и доставка: Docker Compose, GitHub Actions, GHCR.

## Функциональность

- Регистрация с подтверждением, session-cookie authentication, RBAC и управление администраторами.
- Импорт DOCX с изображениями, разбиение текста на слайды, inline-редактирование в preview.
- Послойные макеты, стили текстовых тегов, общая библиотека подложек.
- Экспорт PPTX, локальное удаление фона через rembg.

## Repository layout

| Каталог | Назначение |
| --- | --- |
| `app/` | HTTP handlers, ORM, services, templates, static assets |
| `tests/` | unit, integration, system, UI, live HTTP, load |
| `docker/` | образы приложения и PostgreSQL, Compose services |
| `requirements/` | runtime и отдельные test dependencies |
| `scripts/` | bootstrap БД, legacy migration, Allure runner |
| `docs/` | архитектура и эксплуатация |
| `.github/workflows/` | CI и публикация образа |

## Local deployment

Docker с Linux engine, Compose ≥ 2.20. Конфигурация: `.env.docker.example` → `.env.docker`.

```shell
docker compose --env-file .env.docker up -d --build --wait
docker compose --env-file .env.docker logs -f web
docker compose --env-file .env.docker stop
```

HTTP: `127.0.0.1:8001`; override — `APP_PORT`. PostgreSQL доступен только в Compose network. Схема и admin accounts инициализируются при первом запуске. Email администраторов должны различаться; минимальная длина superadmin password — 12 символов. `POSTGRES_PASSWORD` должен быть URL-safe.

Persistent storage: `postgres_data`, `uploads`, `generated`, `models`. Bootstrap SQL применяется только к пустому PGDATA; обновление схемы существующей БД выполняется отдельно. Переменные bootstrap не выполняют ротацию паролей.

## Tests

```shell
pip install -r requirements/ui.txt
python -m playwright install chromium
python -m pytest tests --ignore=tests/ui --ignore=tests/live -q
python scripts/run_ui_reports.py --channel chromium
```

`TEST_DATABASE_URL` задаётся через environment или `.env.test`; имя БД должно оканчиваться на `_test`. Изоляция backend-тестов: schema per test и временные файлы. UI: Chromium, POM, TestClient transport. `tests/live` проверяет Compose deployment по TCP/HTTP. Внешние AI API исключены из покрытия. [Test suites](tests/README.md).

## CI/CD

[Workflow CI](https://github.com/enotokyst/pet/actions/workflows/ci.yml): `push`, `pull_request`, `workflow_dispatch`. Ручной запуск — **Actions → CI → Run workflow**.

Backend и UI выполняются на отдельных Ubuntu runners с PostgreSQL service containers. Следующий job собирает образы, поднимает Compose stack и выполняет live lifecycle test. Cleanup выполняется через `always()`. Успешный запуск `main` публикует `ghcr.io/enotokyst/pet:<commit-sha>` и `latest`.

Artifacts, retention 14 дней:

| Artifact | Содержимое |
| --- | --- |
| `allure-html` | standalone HTML report |
| `allure-results-and-attachments` | JSON, PNG, failure traces |
| `reports-ui` | полный UI run, JUnit, exit codes |
| `reports-backend` | JUnit |
| `reports-live` | JUnit и Compose logs |

Allure attachments: `Failure` — снимок при падении; `Expected error` — состояние после fault injection; `Final UI state` — перед teardown. Снимки доступны в деталях теста. Для HTML из `allure-html` требуется распаковка архива.

## Scope

Хранение файлов рассчитано на один хост. TLS termination, внешнее развёртывание и автоматические миграции не включены. Нагрузочный профиль находится в `tests/load`; baseline производительности не установлен. SQLite поддерживается только как источник legacy migration.

[Architecture](docs/ARCHITECTURE.md) · [Editor](docs/DESIGNER.md) · [Operations](docs/DOCKER_AND_CI.md) · [Contributing](CONTRIBUTING.md)
