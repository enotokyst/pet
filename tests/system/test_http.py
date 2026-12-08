import pytest


@pytest.mark.parametrize('method,path,status', [
    ('GET','/health',200), ('POST','/health',405), ('DELETE','/health',405),
    ('PUT','/register',405), ('PATCH','/login',405), ('GET','/not-a-route',404),
])
def test_methods_and_routes(client, method, path, status):
    assert client.request(method,path,follow_redirects=False).status_code == status


@pytest.mark.parametrize('path', ['/presentation/invalid/edit','/api/slides/invalid/design'])
def test_invalid_path_parameter(actors,path):
    assert actors[0].request('GET',path).status_code == 422


def test_missing_resource_and_invalid_design(actors):
    alice = actors[0]
    assert alice.request('GET','/presentation/999999/edit').status_code == 404
    _, slide = alice.create('validation')
    before = alice.request('GET',f'/api/slides/{slide}/design').json()
    response = alice.request('POST',f'/api/slides/{slide}/design',json={})
    assert response.status_code == 422
    assert alice.request('GET',f'/api/slides/{slide}/design').json() == before


@pytest.mark.parametrize('path', ['/dashboard','/presentation/new','/api/designer/tags','/layouts'])
def test_anonymous_protected_routes(client,path):
    response = client.get(path,follow_redirects=False)
    assert response.status_code in (303,401)
    if response.status_code == 303:
        assert '/login' in response.headers['location']
