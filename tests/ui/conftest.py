import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import allure
import pytest
from .pages import AuthPage, BASE


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    setattr(item, 'rep_' + report.when, report)
    # Capture at the failure point, before fixture finalizers can change the page.
    page = getattr(item, '_ui_page', None)
    if report.failed and page is not None:
        try:
            allure.attach(page.screenshot(full_page=True, timeout=5000),
                          f'Failure — {report.when}', allure.attachment_type.PNG)
        except Exception as error:
            allure.attach(str(error), 'Screenshot capture error', allure.attachment_type.TEXT)


@pytest.fixture(autouse=True)
def no_ai(monkeypatch):
    import requests
    import httpx
    def forbidden(*args, **kwargs):
        raise AssertionError('External HTTP/AI is forbidden in UI suite')
    monkeypatch.setattr(requests.sessions.Session, 'request', forbidden)
    monkeypatch.setattr(httpx.AsyncClient, 'send', forbidden)


@pytest.fixture
def ui(browser, client, request, tmp_path):
    # Реальный браузер, отдельные cookies, PostgreSQL из родительской fixture.
    context = browser.new_context(service_workers='block', accept_downloads=True)
    context.tracing.start(screenshots=True, snapshots=True, sources=True)
    traffic = []
    errors = []
    def bridge(route):
        incoming = route.request
        if urlsplit(incoming.url).netloc != urlsplit(BASE).netloc:
            route.abort()
            return
        headers = dict(incoming.all_headers())
        # TestClient декодирует gzip; просим исходный ответ без компрессии.
        headers['accept-encoding'] = 'identity'
        # Не используем случайно cookies предыдущего запроса TestClient.
        headers['cookie'] = headers.get('cookie', '')
        response = client.request(incoming.method, incoming.url,
            headers=headers, content=incoming.post_data_buffer, follow_redirects=False)
        outgoing = {k:v for k,v in response.headers.items()
                    if k.lower() in {'content-type','location','set-cookie','content-disposition'}}
        traffic.append({'method':incoming.method,'path':urlsplit(incoming.url).path,'status':response.status_code})
        if response.status_code == 303 and incoming.method == 'GET':
            # В этом in-process транспорте навигационные GET-redirect выполняются
            # отдельной навигацией: Chrome иначе пытается подключиться к несуществующему сокету.
            # HTTP-статусы redirect отдельно проверяются TestClient-набором.
            destination = json.dumps(response.headers['location']).replace('<','\\u003c')
            outgoing.pop('location', None)
            outgoing['content-type'] = 'text/html; charset=utf-8'
            route.fulfill(status=200,headers=outgoing,
                          body=f'<script>location.replace({destination})</script>')
            return
        route.fulfill(status=response.status_code, headers=outgoing, body=response.content)
    context.route('**/*', bridge)
    page = context.new_page()
    request.node._ui_page = page
    page.on('pageerror', lambda error: errors.append(str(error)))
    yield page
    try:
        failed = any(getattr(request.node, 'rep_' + stage, None) and getattr(request.node, 'rep_' + stage).failed
                     for stage in ('setup','call'))
        try:
            allure.attach(page.screenshot(full_page=True, timeout=5000),
                          'Final UI state', allure.attachment_type.PNG)
        except Exception as error:
            allure.attach(str(error), 'Final screenshot unavailable', allure.attachment_type.TEXT)
        if failed:
            trace = tmp_path / 'trace.zip'
            context.tracing.stop(path=trace)
            allure.attach.file(str(trace), name='Playwright trace', extension='zip')
        else:
            context.tracing.stop()
        # Записываем только методы/пути/статусы, без паролей, cookies и тел форм.
        allure.attach(json.dumps(traffic,ensure_ascii=False), 'HTTP statuses', allure.attachment_type.JSON)
        allure.attach(json.dumps(errors,ensure_ascii=False), 'Browser errors', allure.attachment_type.JSON)
    finally:
        context.close()


@pytest.fixture
def account(client):
    # Подготовка отдельного теста входа не зависит от теста регистрации.
    from app import database
    from app.models import User
    email = f'ui-{uuid4().hex}@example.test'
    password = 'ui-test-password'
    async def create():
        async with database.AsyncSessionLocal() as db:
            user = User(email=email,role='USER',status='CONFIRMED',is_active=True)
            user.set_password(password)
            db.add(user)
            await db.commit()
    client.portal.call(create)
    return email, password


@pytest.fixture
def logged_ui(ui, account):
    auth = AuthPage(ui)
    auth.login(*account)
    auth.expect_logged_in()
    return ui
