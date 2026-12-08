# Development

Python 3.13, PostgreSQL 18. Dependencies: `requirements/test.txt` для backend, `requirements/ui.txt` для Playwright/Allure, `requirements/load.txt` для Locust.

## Database

Runtime configuration: `.env.example`. Test configuration: `.env.test.example`. `scripts/prepare_database.py` предназначен для пустой схемы. Изменения существующей схемы оформляются отдельной миграцией. Runtime startup выполняет provisioning admin accounts без DDL.

`AsyncSession` scoped to request; общий mutable session state между запросами недопустим. В тестах используются отдельные схемы и временные каталоги.

## Validation

```shell
python -m pytest tests --ignore=tests/ui --ignore=tests/live -q
python scripts/run_ui_reports.py --channel chromium
git diff --check
```

Для UI требуются Chromium и Java. Live suite запускается только против disposable deployment с `RUN_LIVE_TESTS=1`. Изменения HTTP-контракта сопровождаются обновлением API assertions и соответствующих Page Objects.

## Review

PR содержит описание изменения поведения, затронутые контракты и результаты проверок. Merge — после review и успешного CI. Branch protection настраивается отдельно от workflow.

Секреты, пользовательские файлы и test artifacts исключены из version control. Runtime-код, тестовые fixtures и deployment configuration размещаются в `app/`, `tests/` и `docker/` соответственно.
