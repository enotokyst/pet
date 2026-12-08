from copy import deepcopy
from types import SimpleNamespace

import pytest
from docx import Document

from app.designs import (design_from_preset, design_to_source, materialize_design,
                         normalize_design, parse_tagged_text)
from app.services import extract_docx_text, get_layout_preset, structure_text


@pytest.mark.parametrize('source', [
    'До\n[код]for i in range(3):\n    print(i)\n[!код]\nПосле',
    '[код]a[!код][код]b[!код]',
    'Неизвестный [цитата]текст[!цитата] и [код]незакрытый',
    '[код][!код]',
    '   ',
])
def test_materialization_preserves_source_and_layer_order_independence(source):
    template = design_from_preset(get_layout_preset('aurora_split'))
    slide = SimpleNamespace(title='Заголовок', text_content=source, image_path=None)
    doc = materialize_design(template, slide)
    doc['layers'].reverse()
    assert design_to_source(doc) == ('Заголовок', source)
    assert design_to_source(materialize_design(doc, slide)) == ('Заголовок', source)


def test_rebind_keeps_manual_geometry_and_style():
    slide = SimpleNamespace(title='Title', text_content='До[код]one[!код]после', image_path=None)
    doc = materialize_design(design_from_preset(get_layout_preset('aurora_split')), slide)
    code = next(layer for layer in doc['layers'] if layer['binding'] == 'tag:код')
    code.update(x=63, y=40, w=30, h=20)
    code['style'].update(font_size=29, italic=True)
    slide.text_content = 'До[код]two\n    indented[!код]после'
    rebound = materialize_design(doc, slide)
    actual = next(layer for layer in rebound['layers'] if layer['binding'] == 'tag:код')
    assert actual['x'] == 63 and actual['style']['font_size'] == 29
    assert actual['text'] == 'two\n    indented'


def test_structure_does_not_split_tagged_code_or_lose_indentation():
    code = 'for i in range(3):\n    print("a. b.")\n\n    pass'
    slides = structure_text(f'Начало. [код]{code}[!код] Конец.', max_slides=8)
    blocks = [block for slide in slides for block in parse_tagged_text(slide['text']) if block['tag']]
    assert blocks == [{'tag':'код', 'text':code}]


def test_docx_keeps_code_indentation_and_empty_paragraphs(tmp_path):
    path = tmp_path / 'source.docx'
    document = Document()
    for text in ['[код]for i in range(3):', '    print(i)', '', '[!код]']:
        document.add_paragraph(text)
    document.save(path)
    assert extract_docx_text(path) == '[код]for i in range(3):\n    print(i)\n\n[!код]'


@pytest.mark.parametrize('bad', [float('nan'), float('inf'), -5, 101])
def test_geometry_rejects_invalid_values(bad):
    doc = design_from_preset(get_layout_preset('aurora_split'))
    doc['layers'][0]['x'] = bad
    with pytest.raises(ValueError):
        normalize_design(doc)
