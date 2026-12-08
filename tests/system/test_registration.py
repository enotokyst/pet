import pytest
from sqlalchemy import select, func


@pytest.mark.parametrize('email,password', [('invalid','123456'), ('a@b.test','123'), ('','123456')])
def test_invalid_registration_creates_no_user(client, email, password):
    from app import database
    from app.models import User
    async def count():
        async with database.AsyncSessionLocal() as db:
            return await db.scalar(select(func.count()).select_from(User))
    before = client.portal.call(count)
    response = client.post('/register', data={'email':email,'password':password}, follow_redirects=False)
    assert response.status_code == 303
    assert client.portal.call(count) == before


def test_duplicate_registration_and_pending_login(client):
    data = {'email':'duplicate@example.test','password':'abcdef123'}
    for _ in range(2):
        assert client.post('/register', data=data, follow_redirects=False).status_code == 303
    response = client.post('/login', data=data, follow_redirects=False)
    assert response.headers['location'].endswith('/login')
    from app import database
    from app.models import User
    async def check():
        async with database.AsyncSessionLocal() as db:
            users = (await db.scalars(select(User).where(User.email == data['email']))).all()
            assert len(users) == 1 and users[0].status == 'NEW'
            assert users[0].password_hash != data['password']
            assert users[0].check_password(data['password'])
    client.portal.call(check)


def test_concurrent_duplicate_registration_is_handled(client, monkeypatch):
    import asyncio
    from sqlalchemy.ext.asyncio import AsyncSession
    from conftest import simultaneous
    email = 'same-race@example.test'
    original = AsyncSession.execute
    arrived = 0
    event = None
    async def synchronized(session, statement, *args, **kwargs):
        nonlocal arrived, event
        result = await original(session, statement, *args, **kwargs)
        # Заставляем оба запроса прочитать отсутствие email до INSERT.
        if getattr(statement, 'is_select', False) and email in statement.compile().params.values():
            if event is None:
                event = asyncio.Event()
            arrived += 1
            if arrived == 2:
                event.set()
            await asyncio.wait_for(event.wait(), 10)
        return result
    monkeypatch.setattr(AsyncSession,'execute',synchronized)
    def register():
        return client.post('/register',data={'email':email,'password':'race-password'},follow_redirects=False)
    results = simultaneous([register,register])
    assert arrived == 2
    assert all(r.status_code == 303 for r in results)
