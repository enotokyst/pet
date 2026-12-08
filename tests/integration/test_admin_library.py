from io import BytesIO
import json

import pytest
from bs4 import BeautifulSoup
from PIL import Image
from sqlalchemy import select

from app.designs import design_from_preset
from app.services import get_layout_preset


def login(client, email, password='test123'):
    response = client.post('/login',data={'email':email,'password':password},follow_redirects=False)
    assert response.status_code == 303 and response.headers['location'].endswith('/dashboard')


def user(client, email, role='USER'):
    async def insert():
        from app.database import AsyncSessionLocal
        from app.models import User
        async with AsyncSessionLocal() as db:
            item=User(email=email,role=role,status='CONFIRMED',is_active=True)
            item.set_password('test123')
            db.add(item)
            await db.commit()
            return item.id
    return client.portal.call(insert)


def stored_user(client, email):
    async def read():
        from app.database import AsyncSessionLocal
        from app.models import User
        async with AsyncSessionLocal() as db:
            item=(await db.execute(select(User).where(User.email==email))).scalar_one()
            return dict(id=item.id,role=item.role,status=item.status,is_active=item.is_active)
    return client.portal.call(read)


def publish(client, name, public=True, image=False):
    document=design_from_preset(get_layout_preset('aurora_split'))
    if image:
        buffer=BytesIO()
        Image.new('RGB',(80,80),'orange').save(buffer,'PNG')
        uploaded=client.post('/api/designer/assets',files={'file':('background.png',buffer.getvalue(),'image/png')}).json()
        document['background']['image']=uploaded['url']
    response=client.post('/api/layouts',json={'name':name,'document':document,'is_public':public})
    assert response.status_code == 200, response.text
    return response.json()


def apply_to_presentation(client, layout):
    response=client.post('/presentation/new',data={'title':'Using shared design','source_text':'Текст.','layout_name':layout['key']})
    assert response.url.path.endswith('/edit'),response.text
    slide_id=BeautifulSoup(response.text,'html.parser').select_one('.slide-editor')['id'].split('-')[-1]
    return slide_id,response.url.path


def test_main_admin_exists_beside_test_admin_and_manages_admins(client):
    assert stored_user(client,'admin@example.com')['role']=='ADMIN'
    assert stored_user(client,'owner@example.com')['role']=='SUPERADMIN'
    uid=user(client,'staff@example.com')
    login(client,'owner@example.com','test-owner-password')
    assert 'Назначить админом' in client.get('/admin').text
    assert client.post(f'/admin/user/{uid}/action',data={'action':'make_admin'}).status_code==200
    assert stored_user(client,'staff@example.com')['role']=='ADMIN'
    login(client,'staff@example.com')
    assert client.get('/admin').status_code==200
    login(client,'owner@example.com','test-owner-password')
    client.post(f'/admin/user/{uid}/action',data={'action':'remove_admin'})
    assert stored_user(client,'staff@example.com')['role']=='USER'
    client.post(f'/admin/user/{uid}/action',data={'action':'make_admin'})
    client.post(f'/admin/user/{uid}/action',data={'action':'delete'})
    assert stored_user(client,'staff@example.com')['status']=='DELETED'
    response=client.post('/login',data={'email':'staff@example.com','password':'test123'})
    assert response.url.path=='/login' and 'недоступен' in response.text


@pytest.mark.parametrize('action',['make_admin','remove_admin','premium','user','delete','block','unblock','confirm'])
def test_ordinary_admin_cannot_manage_other_admins_or_main_admin(admin_client,action):
    other=user(admin_client,'other-admin@example.com','ADMIN')
    owner=stored_user(admin_client,'owner@example.com')['id']
    for target in [other,owner]:
        response=admin_client.post(f'/admin/user/{target}/action',data={'action':action})
        assert response.status_code==403
    ordinary=user(admin_client,'ordinary@example.com')
    assert admin_client.post(f'/admin/user/{ordinary}/action',data={'action':'make_admin'}).status_code==403


def test_main_admin_cannot_remove_or_demote_self_and_old_sessions_lose_admin_rights(client):
    owner=stored_user(client,'owner@example.com')['id']
    uid=user(client,'staff@example.com','ADMIN')
    login(client,'staff@example.com')
    staff_cookie=client.cookies.get('session')
    login(client,'owner@example.com','test-owner-password')
    for action in ['delete','user','remove_admin','block']:
        assert client.post(f'/admin/user/{owner}/action',data={'action':action}).status_code==403
    client.post(f'/admin/user/{uid}/action',data={'action':'remove_admin'})
    client.cookies.clear()
    client.cookies.set('session',staff_cookie)
    assert client.get('/admin').status_code==403


def test_registration_cannot_choose_admin_role(client):
    client.post('/register',data={'email':'fake@example.com','password':'test123','role':'SUPERADMIN'})
    assert stored_user(client,'fake@example.com')['role']=='USER'


def test_public_library_visible_to_all_but_editable_only_by_owner_or_admin(client):
    author=user(client,'author@example.com')
    user(client,'reader@example.com')
    login(client,'author@example.com')
    shared=publish(client,'Общая оранжевая',image=True)
    private=publish(client,'Личная секретная',public=False)
    login(client,'reader@example.com')
    library=client.get('/layouts').text
    assert shared['name'] in library and private['name'] not in library
    assert 'Создать копию' in library
    assert client.get(shared['edit_url']).status_code==403
    assert client.post(f"/api/layouts/{shared['id']}",json={'name':'Changed','document':shared['document']}).status_code==403
    assert shared['key'] in client.get('/presentation/new').text
    sid,url=apply_to_presentation(client,shared)
    document=client.get(f'/api/slides/{sid}/design').json()['document']
    assert document['background']==shared['document']['background']
    assert client.get(document['background']['image']).status_code==200
    assert client.post(url.replace('/edit','/generate')).headers['content-type'].startswith('application/vnd.openxmlformats')
    # Publication can be withdrawn; existing saved presentations remain editable.
    login(client,'author@example.com')
    result=client.post(f"/api/layouts/{shared['id']}",json={**shared,'is_public':False})
    assert result.status_code==200
    login(client,'reader@example.com')
    assert shared['name'] not in client.get('/layouts').text
    assert client.post(f'/api/slides/{sid}/design',json={'document':document}).status_code==200
    copied=client.post('/api/layouts',json={'name':'Моя сохранённая копия','document':document})
    assert copied.status_code==200


def test_popularity_counts_distinct_users_after_save_not_views_or_repeated_edits(client):
    user(client,'author@example.com')
    user(client,'reader1@example.com')
    user(client,'reader2@example.com')
    login(client,'author@example.com')
    popular=publish(client,'Популярная')
    newest=publish(client,'Новая')
    login(client,'reader1@example.com')
    client.get('/layouts');client.get(f"/layouts/new?preset={popular['key']}")
    soup=BeautifulSoup(client.get('/layouts?view=public').text,'html.parser')
    assert soup.select_one(f'[data-layout-id="{popular["id"]}"]')['data-popularity']=='0'
    sid,_=apply_to_presentation(client,popular)
    document=client.get(f'/api/slides/{sid}/design').json()['document']
    for _ in range(3):
        assert client.post(f'/api/slides/{sid}/design',json={'document':document}).status_code==200
    apply_to_presentation(client,popular)
    login(client,'reader2@example.com')
    apply_to_presentation(client,popular)
    soup=BeautifulSoup(client.get('/layouts?view=public').text,'html.parser')
    cards=soup.select('[data-layout-id]')
    assert cards[0]['data-layout-id']==str(popular['id'])
    assert cards[0]['data-popularity']=='2'
    assert cards[1]['data-popularity']=='0'
    newest_cards=BeautifulSoup(client.get('/layouts?sort=new&view=public').text,'html.parser').select('[data-layout-id]')
    assert newest_cards[0]['data-layout-id']==str(newest['id'])
