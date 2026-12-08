"""Только выделенный тестовый стенд; никакие AI endpoints не вызываются."""
import json
import os
from pathlib import Path
from queue import Queue, Empty
from uuid import uuid4
from io import BytesIO
from zipfile import ZipFile
from locust import HttpUser, task, between, events
from locust.exception import StopUser

accounts = Queue()


@events.test_start.add_listener
def load_accounts(environment, **kwargs):
    # Явное включение защищает от случайного запуска на основном проекте.
    if os.getenv('PRESENTAI_LOAD_TEST') != '1':
        raise RuntimeError('Set PRESENTAI_LOAD_TEST=1 for a dedicated disposable test deployment')
    while not accounts.empty():
        accounts.get_nowait()
    rows = json.loads(Path(os.environ['LOAD_ACCOUNTS_FILE']).read_text(encoding='utf-8'))
    if len({r['email'] for r in rows}) != len(rows):
        raise ValueError('Each virtual user needs a unique confirmed account')
    for row in rows:
        accounts.put(row)


class PresentationUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        try:
            self.account = accounts.get_nowait()
        except Empty:
            raise StopUser('Not enough unique accounts')
        with self.client.post('/login', data=self.account, allow_redirects=False,
                              catch_response=True, timeout=20) as response:
            if response.status_code != 303 or not response.headers.get('Location','').endswith('/dashboard'):
                response.failure('Login failed')
                raise StopUser()
        self.marker = 'load-' + uuid4().hex
        with self.client.post('/presentation/new', data={'title':self.marker,'source_text':self.marker},
                              allow_redirects=False, catch_response=True, timeout=30) as response:
            if response.status_code != 303 or '/edit' not in response.headers.get('Location',''):
                response.failure('Create failed')
                raise StopUser()
            self.base = response.headers['Location'].removesuffix('/edit')

    @task(5)
    def read(self):
        with self.client.get(self.base+'/preview', name='/presentation/:id/preview',
                             catch_response=True, timeout=30) as response:
            if response.status_code != 200 or self.marker not in response.text:
                response.failure('Missing own content / wrong session')

    @task(1)
    def generate(self):
        with self.client.post(self.base+'/generate', name='/presentation/:id/generate',
                              catch_response=True, timeout=90) as response:
            try:
                assert response.status_code == 200
                with ZipFile(BytesIO(response.content)) as archive:
                    slides = b''.join(archive.read(p) for p in archive.namelist()
                                      if p.startswith('ppt/slides/slide') and p.endswith('.xml'))
                assert self.marker.encode() in slides
            except Exception:
                response.failure('Invalid PPTX or cross-user content')

    def on_stop(self):
        self.client.get('/logout', name='/logout', timeout=20)
        # Аккаунты намеренно не возвращаются в очередь: данные остаются до сброса стенда.
