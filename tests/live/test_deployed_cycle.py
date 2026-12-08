"""Exercise real TCP/HTTP against an explicitly selected disposable deployment."""
import os
from io import BytesIO
from urllib.parse import urlparse
from uuid import uuid4

import pytest
import requests
from bs4 import BeautifulSoup
from pptx import Presentation


@pytest.mark.skipif(os.getenv('RUN_LIVE_TESTS') != '1', reason='Requires disposable Compose deployment')
def test_registration_confirmation_login_export_cycle():
    base = os.environ['LIVE_BASE_URL'].rstrip('/')
    assert urlparse(base).hostname in {'localhost', '127.0.0.1'}, 'Only a local disposable deployment is allowed'
    marker = 'live-' + uuid4().hex
    email = marker + '@example.test'
    password = 'live-test-password'

    def request(session, method, path, **kwargs):
        # Use actual sockets, finite timeouts and explicit redirect assertions.
        return session.request(method, base + path, timeout=30, allow_redirects=False, **kwargs)

    with requests.Session() as user, requests.Session() as admin:
        health = request(user, 'GET', '/health')
        assert health.status_code == 200 and health.json()['status'] == 'ok'
        assert request(user, 'POST', '/register', data={'email': email, 'password': password}).status_code == 303
        login = request(admin, 'POST', '/login', data={
            'email': os.environ['ADMIN_EMAIL'], 'password': os.environ['ADMIN_PASSWORD']})
        assert login.status_code == 303 and login.headers['location'].endswith('/dashboard')
        response = request(admin, 'GET', '/admin')
        assert response.status_code == 200
        rows = BeautifulSoup(response.text, 'html.parser').select('tr')
        row = next(row for row in rows if email in row.get_text())
        action = row.select_one('form')['action']
        assert request(admin, 'POST', urlparse(action).path, data={'action': 'confirm'}).status_code == 303
        login = request(user, 'POST', '/login', data={'email': email, 'password': password})
        assert login.status_code == 303 and login.headers['location'].endswith('/dashboard')
        created = request(user, 'POST', '/presentation/new', data={
            'title': marker, 'source_text': marker, 'layout_name': 'aurora_split'})
        assert created.status_code == 303
        deck_path = urlparse(created.headers['location']).path.removesuffix('/edit')
        preview = request(user, 'GET', deck_path + '/preview')
        assert preview.status_code == 200 and marker in preview.text
        exported = request(user, 'POST', deck_path + '/generate')
        assert exported.status_code == 200
        deck = Presentation(BytesIO(exported.content))
        assert any(marker in shape.text for slide in deck.slides for shape in slide.shapes if shape.has_text_frame)
        downloaded = request(user, 'GET', deck_path + '/download')
        assert downloaded.status_code == 200 and downloaded.content == exported.content
        assert request(user, 'GET', '/logout').status_code == 303
        assert request(user, 'GET', deck_path + '/download').status_code == 303
