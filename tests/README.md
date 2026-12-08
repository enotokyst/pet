# Test suite

| Directory | Scope | Infrastructure |
| --- | --- | --- |
| `unit` | Text processing, design normalization, service error handling | Python, mocks |
| `integration` | Routes, permissions, designer, DOCX and PostgreSQL migration | PostgreSQL, TestClient |
| `system` | Generation cycle, HTTP errors, request isolation and races | PostgreSQL, TestClient |
| `ui` | Playwright Page Objects, full UI cycle, injected HTTP failures | Chromium, isolated PostgreSQL |
| `live` | Registration → confirmation → login → preview → PPTX download over real HTTP | Disposable running Compose stack |
| `load` | Locust workloads with separate user sessions | Dedicated disposable deployment |

Install `requirements/test.txt` for backend tests or `requirements/ui.txt` for UI and Allure. Configure a dedicated `*_test` database using `.env.test.example`.

```shell
python -m pytest tests --ignore=tests/ui --ignore=tests/live -q
python scripts/run_ui_reports.py --channel chromium
```

Each database test creates its own schema. Files are written into temporary directories. UI tests use a real browser with requests routed into TestClient; they do not cover the TCP server. The separate `live` suite covers real Uvicorn/Compose HTTP. It only runs with `RUN_LIVE_TESTS=1`, `LIVE_BASE_URL` pointing to localhost, and `ADMIN_EMAIL` / `ADMIN_PASSWORD` for a disposable deployment. It creates persistent test accounts and presentations; CI removes the entire disposable stack afterwards. Never point it at your working database.

External neural-network APIs are not tested. See [UI and Allure](ui/README.md), [HTTP and concurrency](system/README.md) and [load testing](load/README.md).
