import pytest


@pytest.mark.parametrize('body,status', [('not-json',400),('[]',422),('null',422),('"error"',422),('{}',422)])
def test_bad_request_body_does_not_change_slide(actors,body,status):
    alice = actors[0]
    _, slide = alice.create('tamper-protection')
    path = f'/api/slides/{slide}/design'
    before = alice.request('GET',path).json()
    response = alice.request('POST',path,content=body)
    assert response.status_code == status
    assert alice.request('GET',path).json() == before


def test_oversized_json_rejected(actors):
    alice = actors[0]
    _,slide = alice.create('size-limit')
    path = f'/api/slides/{slide}/design'
    before = alice.request('GET',path).json()
    assert alice.request('POST',path,content=b'x'*(2*1024*1024+1)).status_code == 413
    assert alice.request('GET',path).json() == before


def test_forged_session_cookie_is_not_authenticated(client):
    response = client.get('/api/designer/tags',headers={'Cookie':'session=forged-admin-session'},follow_redirects=False)
    assert response.status_code == 401
