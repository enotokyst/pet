from copy import deepcopy
from io import BytesIO
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from docx import Document
from PIL import Image
from pptx import Presentation as PowerPoint

from app.designs import apply_design_layout, design_from_preset, design_to_source, materialize_design
from app.services import get_layout_preset


def png(color):
    buffer = BytesIO()
    Image.new('RGB', (80, 50), color).save(buffer, 'PNG')
    return buffer.getvalue()


def source_document():
    document = Document()
    document.add_heading('Слайд 1: Первый', level=1)
    document.add_paragraph('Текст первого слайда. [код]print(1)[!код]')
    document.add_picture(BytesIO(png('red')))
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).paragraphs[0].add_run().add_picture(BytesIO(png('green')))
    document.add_heading('Слайд 2: Второй', level=1)
    document.add_paragraph('Текст второго слайда.')
    document.add_picture(BytesIO(png('blue')))
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def create_docx(client, **data):
    response = client.post('/presentation/new', data={'title':'Документ', **data},
                           files={'docx_file':('source.docx', source_document(), 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')})
    assert response.url.path.endswith('/edit'), response.text
    slide_ids = [item['id'].split('-')[-1] for item in BeautifulSoup(response.text, 'html.parser').select('article.slide-editor')]
    return response.url.path.removesuffix('/edit'), slide_ids


def test_docx_images_are_automatically_assigned_to_their_slides_and_exported(admin_client):
    url, ids = create_docx(admin_client, auto_structure='on')
    assert len(ids) == 2
    docs = [admin_client.get(f'/api/slides/{sid}/design').json()['document'] for sid in ids]
    assert design_to_source(docs[0])[0] == 'Первый'
    assert '[код]print(1)[!код]' in design_to_source(docs[0])[1]
    assert design_to_source(docs[1])[0] == 'Второй'
    def images(doc):
        return [admin_client.get(layer['src']).content for layer in doc['layers'] if layer['type'] == 'image' and layer['src']]
    assert images(docs[0]) == [png('red'), png('green')]
    assert images(docs[1]) == [png('blue')]
    exported = admin_client.post(url+'/generate')
    deck = PowerPoint(BytesIO(exported.content))
    assert len(deck.slides) == 2
    assert png('blue') not in [shape.image.blob for shape in deck.slides[0].shapes if hasattr(shape, 'image')]
    assert png('blue') in [shape.image.blob for shape in deck.slides[1].shapes if hasattr(shape, 'image')]


@pytest.mark.parametrize('scope', ['all','background','text'])
def test_switch_layout_preserves_unsaved_text_and_extra_images(admin_client, scope):
    _, ids = create_docx(admin_client)
    current = admin_client.get(f'/api/slides/{ids[0]}/design').json()['document']
    title = next(layer for layer in current['layers'] if layer['binding'] == 'title')
    title['text'] = 'Несохранённая правка'
    original = deepcopy(current)
    response = admin_client.post('/api/designer/apply-layout', json={'document':current,'layout_key':'graphite_right','scope':scope})
    assert response.status_code == 200, response.text
    actual = response.json()['document']
    assert design_to_source(actual) == design_to_source(original)
    assert {layer['src'] for layer in actual['layers'] if layer['type']=='image' and layer['src']} == {layer['src'] for layer in original['layers'] if layer['type']=='image' and layer['src']}
    if scope == 'background':
        assert actual['layers'] == original['layers']
    elif scope == 'text':
        assert actual['background'] == original['background']
    else:
        assert actual['background']['image'].endswith('graphite_right.png')
    if scope != 'background':
        assert next(layer for layer in actual['layers'] if layer['binding']=='title')['x'] == 54
    saved = admin_client.post(f'/api/slides/{ids[0]}/design',json={'document':actual, 'layout_key':'graphite_right'})
    assert saved.status_code == 200
    assert admin_client.get(f'/api/slides/{ids[0]}/design').json()['document'] == actual


def fake_remove(source, target):
    with Image.open(source) as image:
        image = image.convert('RGBA')
        image.putalpha(100)
        image.save(target, 'PNG')
    return str(target)


def test_optional_removal_and_restore_metadata_preserve_original(admin_client, monkeypatch):
    monkeypatch.setattr('app.design_routes.remove_image_background', fake_remove)
    plain = admin_client.post('/api/designer/assets',files={'file':('image.png',png('red'),'image/png')}).json()
    cut = admin_client.post('/api/designer/assets',files={'file':('image.png',png('red'),'image/png')},data={'remove_background':'true'}).json()
    assert plain['url'] == plain['original_url']
    assert cut['url'] != cut['original_url']
    assert Image.open(BytesIO(admin_client.get(cut['url']).content)).getchannel('A').getextrema() == (100,100)
    assert Image.open(BytesIO(admin_client.get(cut['original_url']).content)).mode == 'RGB'
    cut_existing = admin_client.post('/api/designer/remove-background',json={'src':plain['url']})
    assert cut_existing.status_code == 200
    _, ids = create_docx(admin_client)
    doc = admin_client.get(f'/api/slides/{ids[0]}/design').json()['document']
    layer = next(item for item in doc['layers'] if item['binding']=='image')
    layer.update(src=cut['url'], original_src=cut['original_url'], background_removed=True, fit='contain')
    assert admin_client.post(f'/api/slides/{ids[0]}/design',json={'document':doc}).status_code == 200
    loaded = admin_client.get(f'/api/slides/{ids[0]}/design').json()['document']
    assert next(item for item in loaded['layers'] if item['binding']=='image')['original_src'] == cut['original_url']


def test_docx_background_removal_keeps_originals(admin_client, monkeypatch):
    monkeypatch.setattr('app.routes.remove_image_background', fake_remove)
    _, ids = create_docx(admin_client, remove_docx_background='on')
    for sid in ids:
        doc = admin_client.get(f'/api/slides/{sid}/design').json()['document']
        for layer in doc['layers']:
            if layer['type']=='image' and layer['src']:
                assert layer['background_removed'] and layer['original_src'] != layer['src']
                assert admin_client.get(layer['original_src']).status_code == 200


def test_removal_cannot_read_arbitrary_local_files(admin_client):
    response = admin_client.post('/api/designer/remove-background',json={'src':'/media/uploads/../../.env'})
    assert response.status_code == 422


def test_original_editor_layout_switch_keeps_all_docx_pictures(admin_client):
    url, ids = create_docx(admin_client)
    original = admin_client.get(f'/api/slides/{ids[0]}/design').json()['document']
    response = admin_client.post(url+'/edit',data={'action':'save_all',f'layout_{ids[0]}':'tech_grid'})
    assert response.status_code == 200
    actual = admin_client.get(f'/api/slides/{ids[0]}/design').json()['document']
    assert actual['background']['image'].endswith('tech_grid.png')
    assert design_to_source(actual) == design_to_source(original)
    assert {layer['src'] for layer in actual['layers'] if layer['type']=='image' and layer['src']} == {layer['src'] for layer in original['layers'] if layer['type']=='image' and layer['src']}


def test_original_image_form_can_cut_out_docx_image(admin_client, monkeypatch):
    monkeypatch.setattr('app.routes.remove_image_background', fake_remove)
    url, ids = create_docx(admin_client)
    editor = BeautifulSoup(admin_client.get(url+'/edit').text, 'html.parser')
    original_path = editor.select_one('input[name=docx_image_path]')['value']
    response = admin_client.post(f'/slide/{ids[0]}/image', data={'image_source_mode':'docx','docx_image_path':original_path,'remove_image_background':'on'})
    assert response.status_code == 200
    document = admin_client.get(f'/api/slides/{ids[0]}/design').json()['document']
    image = next(layer for layer in document['layers'] if layer['binding']=='image')
    assert image['background_removed']
    assert Path(original_path).name in image['original_src']
    assert image['src'] != image['original_src']
