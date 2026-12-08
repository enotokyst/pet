from conftest import deck_text


def test_full_create_write_read_generate_download_delete_cycle(actors):
    alice = actors[0]
    edit, slide = alice.create('cycle-original')
    response = alice.request('POST', edit, data={'action':'save_all','presentation_title':'cycle-renamed',
        f'title_{slide}':'cycle-heading', f'text_{slide}':'cycle-updated-body', f'layout_{slide}':'aurora_split'})
    assert response.status_code == 303
    base = edit.removesuffix('/edit')
    assert 'cycle-updated-body' in alice.request('GET',base+'/preview').text
    generated = alice.request('POST',base+'/generate')
    assert generated.status_code == 200
    assert 'presentationml.presentation' in generated.headers['content-type']
    assert 'cycle-updated-body' in deck_text(generated.content)
    assert alice.request('GET',base+'/download').content == generated.content
    assert alice.request('POST',f'/slide/{slide}/delete').status_code == 303
    assert alice.request('GET',f'/api/slides/{slide}/design').status_code == 404
    # Пустую презентацию нельзя выгрузить как успешно созданный новый файл.
    assert alice.request('POST',base+'/generate').status_code == 303


def test_generation_failure_then_retry(actors,monkeypatch):
    from app import routes
    alice = actors[0]
    edit,_ = alice.create('retry-content')
    endpoint = edit.removesuffix('/edit')+'/generate'
    real = routes.build_pptx
    def broken(*args,**kwargs):
        raise OSError('simulated export failure')
    monkeypatch.setattr(routes,'build_pptx',broken)
    assert alice.request('POST',endpoint).status_code == 303
    monkeypatch.setattr(routes,'build_pptx',real)
    response = alice.request('POST',endpoint)
    assert response.status_code == 200 and 'retry-content' in deck_text(response.content)
