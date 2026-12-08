import pytest


def test_login_logout_and_wrong_password(client, actors):
    alice, _ = actors
    assert alice.request('GET','/dashboard').status_code == 200
    response = client.post('/login', data={'email':'alice@example.test','password':'wrong'}, follow_redirects=False)
    assert response.headers['location'].endswith('/login')
    client.cookies.clear()
    response = alice.request('GET','/logout')
    assert response.status_code == 303
    # Клиент должен применить cookie очистки; прежний подписанный cookie не отзывается сервером.
    assert client.get('/dashboard', follow_redirects=False).status_code in (303,401)


@pytest.mark.parametrize('action,method', [('edit','GET'),('edit','POST'),('preview','GET'),('generate','POST'),('download','GET')])
def test_foreign_presentation_is_forbidden(actors, action, method):
    alice, bob = actors
    edit, _ = alice.create('alice-private')
    assert bob.request(method, edit.removesuffix('/edit')+'/'+action).status_code == 403


def test_foreign_slide_read_write_delete_is_forbidden(actors):
    alice, bob = actors
    _, slide = alice.create('private-slide')
    for method, path in [('GET',f'/api/slides/{slide}/design'),('POST',f'/api/slides/{slide}/design'),('POST',f'/slide/{slide}/delete')]:
        assert bob.request(method,path).status_code == 403
    assert alice.request('GET',f'/api/slides/{slide}/design').status_code == 200
