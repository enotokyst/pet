import json
import mimetypes
import re
import textwrap
import zipfile
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from docx import Document
from PIL import Image, ImageDraw
from pptx import Presentation as PptxPresentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt


LAYOUT_PRESETS = {
    "aurora_split": {
        "name": "Aurora / справа изображение",
        "description": "Тёмная подложка, текст слева, крупное изображение справа.",
        "background": "aurora_split.png",
        "text_color": "#F7F9FF", "muted_color": "#D2DAF0",
        "title": {"x": 6, "y": 10, "w": 49, "h": 18, "size": 30, "align": "left"},
        "body": {"x": 6, "y": 32, "w": 46, "h": 52, "size": 18, "align": "left"},
        "image": {"x": 58, "y": 16, "w": 36, "h": 68},
    },
    "graphite_right": {
        "name": "Graphite / текст справа",
        "description": "Изображение слева, вертикальный акцент и текстовый блок справа.",
        "background": "graphite_right.png",
        "text_color": "#F6F3EA", "muted_color": "#CFD3DB",
        "title": {"x": 54, "y": 12, "w": 39, "h": 20, "size": 30, "align": "left"},
        "body": {"x": 54, "y": 37, "w": 39, "h": 48, "size": 18, "align": "left"},
        "image": {"x": 6, "y": 12, "w": 38, "h": 76},
    },
    "paper_center": {
        "name": "Paper / центр",
        "description": "Светлый академический макет с центральным заголовком и широким текстом.",
        "background": "paper_center.png",
        "text_color": "#202A38", "muted_color": "#3F4B59",
        "title": {"x": 14, "y": 18, "w": 72, "h": 18, "size": 31, "align": "center"},
        "body": {"x": 15, "y": 40, "w": 70, "h": 43, "size": 19, "align": "center"},
        "image": {"x": 66, "y": 57, "w": 20, "h": 24},
    },
    "editorial_band": {
        "name": "Editorial / цветная полоса",
        "description": "Контрастная левая панель для заголовка, основной текст справа.",
        "background": "editorial_band.png",
        "text_color": "#2C2529", "muted_color": "#554A4E",
        "title": {"x": 5, "y": 14, "w": 25, "h": 52, "size": 29, "align": "left", "color": "#FFF9F2"},
        "body": {"x": 39, "y": 18, "w": 50, "h": 55, "size": 18, "align": "left"},
        "image": {"x": 67, "y": 62, "w": 23, "h": 24},
    },
    "tech_grid": {
        "name": "Tech Grid / технологичный",
        "description": "Тёмная сетка, компактный заголовок сверху и большая рабочая область.",
        "background": "tech_grid.png",
        "text_color": "#EAFBFF", "muted_color": "#B8D2DB",
        "title": {"x": 7, "y": 12, "w": 72, "h": 16, "size": 28, "align": "left"},
        "body": {"x": 7, "y": 33, "w": 52, "h": 50, "size": 18, "align": "left"},
        "image": {"x": 64, "y": 31, "w": 29, "h": 52},
    },
    "warm_cards": {
        "name": "Warm Cards / мягкий",
        "description": "Светлая карточная подложка для учебных и деловых презентаций.",
        "background": "warm_cards.png",
        "text_color": "#3C332F", "muted_color": "#625650",
        "title": {"x": 8, "y": 14, "w": 48, "h": 17, "size": 30, "align": "left"},
        "body": {"x": 8, "y": 36, "w": 47, "h": 47, "size": 18, "align": "left"},
        "image": {"x": 61, "y": 20, "w": 31, "h": 60},
    },
}

DEFAULT_LAYOUT = "aurora_split"


def get_layout_presets(): return LAYOUT_PRESETS

def get_layout_preset(name): return LAYOUT_PRESETS.get(name) or LAYOUT_PRESETS[DEFAULT_LAYOUT]


def extract_docx_text(path):
    doc = Document(path)
    return "\n".join(p.text for p in doc.paragraphs)


def extract_docx_images(path, out_dir):
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    extracted_paths = []
    valid_ext = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
    with zipfile.ZipFile(path, "r") as archive:
        for member in archive.namelist():
            if not member.startswith("word/media/"): continue
            ext = Path(member).suffix.lower()
            if ext not in valid_ext: continue
            target = out_dir / f"docximg_{uuid4().hex[:12]}{ext}"
            with archive.open(member) as src, open(target, "wb") as dst: dst.write(src.read())
            extracted_paths.append(str(target))
    return extracted_paths


def structure_text(text, max_slides=8, tag_styles=None):
    from .designs import parse_tagged_text

    if not isinstance(max_slides, int) or max_slides < 1:
        raise ValueError("Количество слайдов должно быть положительным целым числом.")
    if not (text or "").strip(): return [{"title": "Новая презентация", "text": "Добавьте содержание слайда."}]
    sentences = []
    for block in parse_tagged_text(text, tag_styles):
        if block["tag"] is not None:
            tag = block["tag"]
            sentences.append(f"[{tag}]{block['text']}[!{tag}]")
        else:
            cleaned = re.sub(r"\s+", " ", block["text"]).strip()
            sentences.extend(s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip())
    chunk_size = max(1, (len(sentences) + max_slides - 1) // max_slides)
    slides = []
    for i in range(0, len(sentences), chunk_size):
        group = sentences[i:i + chunk_size]
        title_text = " ".join(block["text"] for block in parse_tagged_text(group[0], tag_styles))
        first = re.sub(r"[^\wА-Яа-яЁё0-9 -]", "", title_text)
        title = " ".join(first.split()[:7]) or f"Слайд {len(slides)+1}"
        if len(title) > 70: title = title[:67] + "…"
        slides.append({"title": title, "text": " ".join(group)})
        if len(slides) >= max_slides: break
    return slides or [{"title": "Основная идея", "text": text}]


def generate_placeholder_image(prompt, out_dir, style="minimal"):
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"img_{uuid4().hex[:10]}.png"
    img = Image.new("RGB", (1280, 720), (24, 28, 38)); draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((80, 80, 1200, 640), radius=36, outline=(100, 150, 255), width=4)
    draw.text((120, 125), "AI IMAGE / PROTOTYPE", fill=(180, 205, 255))
    y = 235
    for line in textwrap.wrap(prompt or "Описание изображения", width=48)[:8]:
        draw.text((120, y), line, fill=(235, 238, 245)); y += 48
    draw.text((120, 585), f"style: {style}", fill=(145, 155, 175)); img.save(path)
    return str(path)


def _candidate_urls_from_bing(html):
    soup = BeautifulSoup(html, "html.parser"); candidates = []
    for tag in soup.select("a.iusc"):
        raw = tag.get("m")
        if not raw: continue
        try: payload = json.loads(raw)
        except Exception: continue
        url = payload.get("murl") or payload.get("turl")
        if url and url.startswith("http"): candidates.append(url)
    for img in soup.find_all("img"):
        url = img.get("data-src") or img.get("src")
        if url and url.startswith("http") and url not in candidates: candidates.append(url)
    return candidates


def fetch_bing_image(query, out_dir, timeout=12):
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
    try:
        response = requests.get("https://www.bing.com/images/search", params={"q": query, "form": "HDRSC2"}, headers=headers, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException:
        return None
    candidates = _candidate_urls_from_bing(response.text)
    for candidate in candidates[:20]:
        try:
            image_response = requests.get(candidate, headers=headers, timeout=timeout); image_response.raise_for_status()
            content_type = image_response.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if not content_type.startswith("image/"): continue
            ext = mimetypes.guess_extension(content_type) or Path(urlparse(candidate).path).suffix or ".jpg"
            if ext.lower() == ".jpe": ext = ".jpg"
            if len(ext) > 5: ext = ".jpg"
            target = out_dir / f"bing_{uuid4().hex[:10]}{ext}"; target.write_bytes(image_response.content)
            return str(target)
        except Exception: continue
    return None


def _hex_rgb(value):
    value = value.lstrip("#"); return RGBColor(int(value[0:2],16), int(value[2:4],16), int(value[4:6],16))

def _pct(value, total_inches): return Inches((value / 100.0) * total_inches)

def _align(value):
    return PP_ALIGN.CENTER if value == "center" else PP_ALIGN.RIGHT if value == "right" else PP_ALIGN.LEFT


def _add_picture_cover(slide, image_path, left, top, width, height):
    picture = slide.shapes.add_picture(str(image_path), left, top, width=width, height=height)
    try:
        with Image.open(image_path) as source: image_ratio = source.width / source.height
        box_ratio = width / height
        if image_ratio > box_ratio:
            crop = max(0, (1 - box_ratio / image_ratio) / 2); picture.crop_left = crop; picture.crop_right = crop
        elif image_ratio < box_ratio:
            crop = max(0, (1 - image_ratio / box_ratio) / 2); picture.crop_top = crop; picture.crop_bottom = crop
    except Exception: pass
    return picture


def build_pptx(presentation, output_path, slide_designs=None):
    from .designs import design_from_preset, materialize_design, render_design_pptx

    prs = PptxPresentation(); prs.slide_width = Inches(13.333); prs.slide_height = Inches(7.5)
    for idx, item in enumerate(presentation.slides):
        document = slide_designs.get(item.id) if slide_designs is not None else None
        if document is None:
            document = materialize_design(design_from_preset(get_layout_preset(item.layout_name)), item)
        render_design_pptx(prs, document)
    Path(output_path).parent.mkdir(parents=True, exist_ok=True); prs.save(output_path); return output_path
