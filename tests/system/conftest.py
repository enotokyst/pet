from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from bs4 import BeautifulSoup
from pptx import Presentation
import pytest


@pytest.fixture(autouse=True)
def no_external_http(monkeypatch):
    # PostgreSQL работает реально; исходящий HTTP к AI/поиску запрещён.
    import requests
    import httpx
    def forbidden(*args, **kwargs):
        raise AssertionError('External HTTP is forbidden in system tests')
    monkeypatch.setattr(requests.sessions.Session, 'request', forbidden)
    monkeypatch.setattr(httpx.AsyncClient, 'send', forbidden)


class Actor:
    def __init__(self, client, cookie):
        self.client, self.cookie = client, cookie

    def request(self, method, path, **kwargs):
        # Явный cookie каждого запроса исключает общий mutable login state.
        return self.client.request(method, path, headers={'Cookie': self.cookie},
                                   follow_redirects=False, **kwargs)

    def create(self, title):
        response = self.request('POST', '/presentation/new', data={
            'title': title, 'source_text': title, 'layout_name': 'aurora_split'})
        assert response.status_code == 303, response.text
        edit = response.headers['location']
        page = self.request('GET', edit)
        assert page.status_code == 200
        slide = BeautifulSoup(page.text, 'html.parser').select_one('article.slide-editor')
        return edit, int(slide['id'].removeprefix('slide-editor-'))


@pytest.fixture
def actors(client):
    from app import database
    from app.models import User
    async def seed():
        async with database.AsyncSessionLocal() as db:
            for name in ('alice', 'bob'):
                user = User(email=f'{name}@example.test', role='USER', status='CONFIRMED', is_active=True)
                user.set_password('test-password')
                db.add(user)
            await db.commit()
    client.portal.call(seed)
    result = []
    for name in ('alice', 'bob'):
        client.cookies.clear()
        response = client.post('/login', data={'email': f'{name}@example.test', 'password': 'test-password'}, follow_redirects=False)
        assert response.status_code == 303 and response.headers['location'].endswith('/dashboard')
        result.append(Actor(client, '; '.join(f'{k}={v}' for k, v in client.cookies.items())))
    client.cookies.clear()
    return result


def deck_text(content):
    # Проверяем содержимое настоящего PPTX, а не только HTTP 200.
    deck = Presentation(BytesIO(content))
    return '\n'.join(shape.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)


def simultaneous(functions):
    # Барьер синхронизирует начало запросов на одном ASGI event loop.
    barrier = Barrier(len(functions))
    def run(function):
        barrier.wait(timeout=10)
        return function()
    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        return list(pool.map(run, functions))
