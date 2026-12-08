"""Read text and image occurrences in document order, retaining slide boundaries."""
import re
from pathlib import Path
from uuid import uuid4

from docx import Document
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from .services import structure_text

SLIDE_HEADING = re.compile(r'^\s*(?:слайд|slide)\b\s*(?:№?\s*\d+)?\s*[:.\-–—]?\s*(.*)$', re.I)


def read_docx_slides(path, out_dir, *, auto_structure=True, tag_styles=None):
    document = Document(path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    blocks, image_paths, extracted = [], [], {}
    for element in document.element.body.iter(qn('w:p')):
        paragraph = Paragraph(element, document)
        text = paragraph.text
        match = SLIDE_HEADING.match(text)
        heading = bool(match or (paragraph.style and paragraph.style.name.startswith(('Heading', 'Заголовок'))))
        title = match.group(1) if match else text.strip()
        images = []
        for image in element.iter():
            rid = image.get(qn('r:embed')) if image.tag == qn('a:blip') else image.get(qn('r:id')) if image.tag == '{urn:schemas-microsoft-com:vml}imagedata' else None
            if not rid or rid not in document.part.related_parts:
                continue
            part = document.part.related_parts[rid]
            extension = Path(str(part.partname)).suffix.lower()
            if extension not in {'.png','.jpg','.jpeg','.gif','.bmp','.webp'}:
                continue
            if rid not in extracted:
                target = out_dir / f'docximg_{uuid4().hex}{extension}'
                target.write_bytes(part.blob)
                extracted[rid] = str(target)
                image_paths.append(str(target))
            images.append(extracted[rid])
        page_break = bool(element.xpath('.//w:br[@w:type="page"]'))
        page_before = bool(element.xpath('.//w:pPr/w:pageBreakBefore'))
        blocks.append(dict(text=text, title=title, heading=heading, images=images, page_break=page_break, page_before=page_before))
    has_boundaries = any(block['heading'] or block['page_break'] or block['page_before'] for block in blocks)
    has_images = any(block['images'] for block in blocks)
    if not has_boundaries and not has_images:
        text = '\n'.join(block['text'] for block in blocks)
        chunks = structure_text(text, tag_styles=tag_styles) if auto_structure else [{'title':'', 'text':text}]
        return [dict(chunk, images=[]) for chunk in chunks], image_paths
    sections, current = [], dict(title='', lines=[], images=[])
    def flush():
        nonlocal current
        if current['title'] or any(line.strip() for line in current['lines']) or current['images']:
            text = '\n'.join(current['lines']).strip('\n')
            fallback = ' '.join(text.split()[:7])[:70] or f'Слайд {len(sections)+1}'
            sections.append(dict(title=current['title'] or fallback, text=text, images=current['images']))
        current = dict(title='', lines=[], images=[])
    for block in blocks:
        if block['page_before']:
            flush()
        if block['heading'] or (block['page_break'] and not block['text'] and not block['images']):
            flush()
            current['title'] = block['title'] if block['heading'] else ''
        elif not has_boundaries and current['images'] and any(line.strip() for line in current['lines']) and block['text'].strip():
            # Without explicit headings, a picture belongs to the preceding text.
            flush()
        if not block['heading']:
            current['lines'].append(block['text'])
        current['images'].extend(block['images'])
        if block['page_break'] and block['text']:
            flush()
    flush()
    return sections or [dict(title='', text='', images=[])], image_paths
