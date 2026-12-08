def test_write_is_persisted_on_new_read(actors):
    alice = actors[0]
    edit, slide = alice.create('persist-before')
    response = alice.request('POST', edit, data={
        'action':'save_all', 'presentation_title':'persist-after',
        f'title_{slide}':'persist-heading', f'text_{slide}':'persist-body'})
    assert response.status_code == 303
    # Новые HTTP-запросы используют новые DB sessions, а не объект прежней записи.
    reread = alice.request('GET',edit)
    assert reread.status_code == 200 and 'persist-body' in reread.text
    dashboard = alice.request('GET','/dashboard')
    assert 'persist-after' in dashboard.text


def test_design_json_roundtrip(actors):
    alice = actors[0]
    _, slide = alice.create('design-roundtrip')
    path = f'/api/slides/{slide}/design'
    before = alice.request('GET',path)
    assert before.status_code == 200
    document = before.json()['document']
    saved = alice.request('POST',path,json={'document':document})
    assert saved.status_code == 200 and saved.json()['saved'] is True
    assert alice.request('GET',path).json()['document'] == saved.json()['document']
