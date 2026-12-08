"""Validated, editable slide documents and lossless tagged text handling."""
from copy import deepcopy
import math
from pathlib import Path
import re

from PIL import Image
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Pt


DEFAULT_STYLE = {
    "font_family": "Arial", "font_size": 18, "bold": False,
    "italic": False, "underline": False, "color": "#202A38",
    "background": "transparent", "align": "left",
}
DEFAULT_TAG_STYLES = {
    name: {**DEFAULT_STYLE, "font_family": "Consolas", "font_size": 16,
           "color": "#EAFBFF", "background": "#17212F"}
    for name in ("код", "code")
}
_TAG_NAME = re.compile(r"^[\w-]{1,40}$", re.UNICODE)
_TOKEN = re.compile(r"\[(!?)([\w-]{1,40})\]", re.UNICODE)
_MEDIA = re.compile(r"^/(?:media/(?:uploads|generated)|static/backgrounds)/[\w .()-]+\.(?:png|jpe?g|webp|gif|bmp)$", re.IGNORECASE)


def _number(value, name, low, high):
    if isinstance(value, bool):
        raise ValueError(f"{name}: требуется число.")
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: требуется число.") from None
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name}: допустимый диапазон {low}–{high}.")
    return value


def _color(value, transparent=False):
    if transparent and value == "transparent":
        return value
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("Цвет должен иметь формат #RRGGBB.")
    return value.upper()


def _text(value):
    if not isinstance(value, str) or len(value) > 500000:
        raise ValueError("Текст слоя должен быть строкой не длиннее 500000 символов.")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value):
        raise ValueError("Текст содержит недопустимые управляющие символы.")
    return value


def normalize_style(style=None):
    if style is None:
        style = {}
    if not isinstance(style, dict):
        raise ValueError("Стиль должен быть объектом.")
    result = {**DEFAULT_STYLE, **{k: v for k, v in style.items() if k in DEFAULT_STYLE}}
    font = result["font_family"]
    if not isinstance(font, str) or not font.strip() or len(font) > 100 or re.search(r"[;{}<>\r\n\\]", font):
        raise ValueError("Некорректное название шрифта.")
    result["font_family"] = font.strip()
    result["font_size"] = _number(result["font_size"], "Размер шрифта", 4, 180)
    for key in ("bold", "italic", "underline"):
        if not isinstance(result[key], bool):
            raise ValueError(f"{key}: требуется логическое значение.")
    result["color"] = _color(result["color"])
    result["background"] = _color(result["background"], transparent=True)
    if result["align"] not in ("left", "center", "right", "justify"):
        raise ValueError("Неизвестное выравнивание текста.")
    return result


def normalize_tag_styles(styles=None):
    if styles is None:
        styles = {}
    if not isinstance(styles, dict) or len(styles) > 100:
        raise ValueError("Настройки тегов должны содержать не более 100 тегов.")
    result = deepcopy(DEFAULT_TAG_STYLES)
    for name, style in styles.items():
        if not isinstance(name, str) or not _TAG_NAME.fullmatch(name):
            raise ValueError("Имя тега: 1–40 букв, цифр, дефисов или подчёркиваний.")
        result[name] = normalize_style(style)
    return result


def _media_url(value):
    if value == "":
        return value
    if not isinstance(value, str) or not _MEDIA.fullmatch(value) or ".." in value:
        raise ValueError("Разрешены только загруженные изображения и встроенные подложки.")
    return value


def _geometry(layer):
    return {
        "x": _number(layer.get("x", 6), "X", 0, 100),
        "y": _number(layer.get("y", 10), "Y", 0, 100),
        "w": _number(layer.get("w", 45), "Ширина", 0.1, 100),
        "h": _number(layer.get("h", 30), "Высота", 0.1, 100),
    }


def normalize_design(document):
    if not isinstance(document, dict) or document.get("version", 1) != 1:
        raise ValueError("Неподдерживаемый формат подложки.")
    background = document.get("background") or {}
    if not isinstance(background, dict):
        raise ValueError("Некорректный фон подложки.")
    raw_layers = document.get("layers", [])
    if not isinstance(raw_layers, list) or len(raw_layers) > 500:
        raise ValueError("Подложка должна содержать не более 500 слоёв.")
    result = {
        "version": 1,
        "background": {"color": _color(background.get("color", "#FFFFFF")),
                       "image": _media_url(background.get("image", ""))},
        "tag_styles": normalize_tag_styles(document.get("tag_styles")),
        "layers": [],
    }
    ids = set()
    for index, raw in enumerate(raw_layers):
        if not isinstance(raw, dict):
            raise ValueError("Слой должен быть объектом.")
        layer_id = raw.get("id", f"layer_{index + 1}")
        if not isinstance(layer_id, str) or not re.fullmatch(r"[\w-]{1,100}", layer_id) or layer_id in ids:
            raise ValueError("Каждому слою требуется уникальный идентификатор.")
        ids.add(layer_id)
        kind = raw.get("type", "text")
        binding = raw.get("binding", "static")
        if kind not in ("text", "image"):
            raise ValueError("Поддерживаются текстовые слои и изображения.")
        if not isinstance(binding, str) or not (binding in ("title", "body", "image", "static") or
                (binding.startswith("tag:") and _TAG_NAME.fullmatch(binding[4:]))):
            raise ValueError("Неизвестное назначение слоя.")
        if (kind == "image" and binding not in ("image", "static")) or (kind == "text" and binding == "image"):
            raise ValueError("Назначение слоя не соответствует его типу.")
        layer = {"id": layer_id, "type": kind, "binding": binding, **_geometry(raw),
                 "text": _text(raw.get("text", "")), "src": _media_url(raw.get("src", "")),
                 "style": normalize_style(raw.get("style"))}
        if kind == "image":
            layer["original_src"] = _media_url(raw.get("original_src", ""))
            layer["background_removed"] = bool(raw.get("background_removed", False))
            layer["fit"] = raw.get("fit", "cover")
            if layer["fit"] not in ("cover", "contain"):
                raise ValueError("Неизвестный способ размещения изображения.")
        if "source_order" in raw:
            layer["source_order"] = _number(raw["source_order"], "Порядок текста", 0, 1000000)
        if "generated_from" in raw:
            generated_from = raw["generated_from"]
            if not isinstance(generated_from, str) or not re.fullmatch(r"[\w-]{1,100}", generated_from):
                raise ValueError("Некорректный исходный слой.")
            layer["generated_from"] = generated_from
        if "flow_box" in raw:
            if not isinstance(raw["flow_box"], dict):
                raise ValueError("Некорректная область текста.")
            layer["flow_box"] = _geometry(raw["flow_box"])
        result["layers"].append(layer)
    return result


def parse_tagged_text(text, tag_styles=None):
    """Return ordered blocks, retaining every character of unknown/malformed tags.

    Recognized, correctly closed blocks are atomic. Nested recognized blocks are
    rejected explicitly because a layer has one typography style.
    """
    text = _text(text or "")
    styles = normalize_tag_styles(tag_styles)
    tokens = list(_TOKEN.finditer(text))
    result, cursor, index = [], 0, 0
    while index < len(tokens):
        token = tokens[index]
        closing, name = token.groups()
        if closing or name not in styles:
            index += 1
            continue
        end_index = next((j for j in range(index + 1, len(tokens))
                          if tokens[j].group(1) == "!" and tokens[j].group(2) == name), None)
        if end_index is None:
            index += 1
            continue
        for nested in tokens[index + 1:end_index]:
            if not nested.group(1) and nested.group(2) in styles:
                raise ValueError("Вложенные теги не поддерживаются. Разместите блоки последовательно.")
        if token.start() > cursor:
            result.append({"tag": None, "text": text[cursor:token.start()]})
        end = tokens[end_index]
        result.append({"tag": name, "text": text[token.end():end.start()]})
        cursor = end.end()
        index = end_index + 1
    if cursor < len(text):
        result.append({"tag": None, "text": text[cursor:]})
    return result or [{"tag": None, "text": text}]


def design_from_preset(preset, tag_styles=None):
    if "design" in preset:
        result = normalize_design(preset["design"])
        if tag_styles is not None:
            result["tag_styles"] = normalize_tag_styles({**result["tag_styles"], **tag_styles})
        return result
    layers = []
    for binding in ("title", "body", "image"):
        box = preset.get(binding)
        if not box:
            continue
        style = {**DEFAULT_STYLE, "font_size": box.get("size", 30 if binding == "title" else 18),
                 "bold": binding == "title", "align": box.get("align", "left"),
                 "color": box.get("color", preset.get("text_color" if binding == "title" else "muted_color", "#202A38"))}
        layers.append({"id": binding, "type": "image" if binding == "image" else "text",
                       "binding": binding, **{key: box[key] for key in ("x", "y", "w", "h")},
                       "text": "", "src": "", "style": style})
    background = preset.get("background", "")
    return normalize_design({"version": 1, "background": {"color": "#FFFFFF", "image": f"/static/backgrounds/{background}" if background else ""},
                             "tag_styles": normalize_tag_styles(tag_styles), "layers": layers})


def _slide_value(slide, key, default=""):
    return (slide.get(key, default) if isinstance(slide, dict) else getattr(slide, key, default)) or default


def _path_to_url(value):
    if not value:
        return ""
    if isinstance(value, str) and _MEDIA.fullmatch(value):
        return _media_url(value)
    from . import web
    path = Path(value).resolve()
    for directory, prefix in ((web.UPLOAD_DIR, "/media/uploads/"), (web.GENERATED_DIR, "/media/generated/")):
        if path.parent == Path(directory).resolve():
            return _media_url(prefix + path.name)
    return ""


def _binding(block):
    return "tag:" + block["tag"] if block["tag"] is not None else "body"


def materialize_design(template, slide, tag_styles=None):
    document = normalize_design(template)
    styles = normalize_tag_styles({**document["tag_styles"], **(tag_styles or {})})
    document["tag_styles"] = styles
    blocks = parse_tagged_text(_slide_value(slide, "text_content"), styles)
    title, image = _slide_value(slide, "title"), _path_to_url(_slide_value(slide, "image_path"))
    for layer in document["layers"]:
        if layer["binding"] == "title":
            layer["text"] = title
        elif layer["binding"] == "image":
            if layer["src"] != image:
                layer["original_src"] = ""
                layer["background_removed"] = False
            layer["src"] = image

    # Rebinding an edited document with the same structure keeps manual geometry.
    ordered = sorted((layer for layer in document["layers"] if "source_order" in layer), key=lambda item: item["source_order"])
    if len(ordered) == len(blocks) and all(layer["binding"] == _binding(block) for layer, block in zip(ordered, blocks)):
        for layer, block in zip(ordered, blocks):
            layer["text"] = block["text"]
        return document

    # Collapse generated flow children to their original editable body area.
    collapsed = []
    for layer in document["layers"]:
        if layer.get("generated_from") and layer["generated_from"] != layer["id"]:
            continue
        if "flow_box" in layer:
            layer.update(layer["flow_box"])
        layer.pop("source_order", None)
        layer.pop("generated_from", None)
        layer.pop("flow_box", None)
        if layer["binding"] == "body" or layer["binding"].startswith("tag:"):
            layer["text"] = ""
        collapsed.append(layer)
    document["layers"] = collapsed
    body_slots = [layer for layer in collapsed if layer["binding"] == "body"]
    tag_slots = [layer for layer in collapsed if layer["binding"].startswith("tag:")]
    used, assignments = set(), {}
    leftover = []
    for order, block in enumerate(blocks):
        pool = tag_slots if block["tag"] is not None else body_slots
        target = next((layer for layer in pool if layer["id"] not in used and layer["binding"] == _binding(block)), None)
        if target:
            used.add(target["id"])
            assignments.setdefault(target["id"], []).append((order, block))
        else:
            leftover.append((order, block))
    if leftover:
        if not body_slots:
            ids = {layer["id"] for layer in collapsed}
            ident = "body_auto"
            while ident in ids:
                ident += "_"
            slot = {"id": ident, "type": "text", "binding": "body", "x": 6, "y": 32, "w": 88, "h": 58,
                    "text": "", "src": "", "style": deepcopy(DEFAULT_STYLE)}
            collapsed.append(slot)
            body_slots.append(slot)
        assignments.setdefault(body_slots[0]["id"], []).extend(leftover)

    new_layers, ids = [], {layer["id"] for layer in collapsed}
    for slot in collapsed:
        assigned = sorted(assignments.get(slot["id"], []), key=lambda pair: pair[0])
        if not assigned:
            new_layers.append(slot)
            continue
        if slot["binding"].startswith("tag:"):
            order, block = assigned[0]
            slot.update(text=block["text"], source_order=order, style=deepcopy(styles[block["tag"]]))
            new_layers.append(slot)
            continue
        flow = {key: slot[key] for key in ("x", "y", "w", "h")}
        # Keep an empty body anchor if the flow starts with a styled tag.
        body_used = False
        if not any(block["tag"] is None for _, block in assigned):
            anchor = deepcopy(slot)
            anchor.update(h=0.1, flow_box=flow, generated_from=slot["id"])
            new_layers.append(anchor)
        weights = []
        for _, block in assigned:
            style = styles[block["tag"]] if block["tag"] else slot["style"]
            chars_per_line = max(5, int(flow["w"] * 9.6 / (style["font_size"] * 0.55)))
            lines = sum(max(1, math.ceil(len(line) / chars_per_line)) for line in block["text"].split("\n"))
            weights.append(max(1, lines) * style["font_size"])
        top = flow["y"]
        for (order, block), weight in zip(assigned, weights):
            layer = deepcopy(slot)
            is_anchor = block["tag"] is None and not body_used
            if is_anchor:
                body_used = True
            else:
                ident = f"{slot['id'][:65]}_part_{order}"
                while ident in ids:
                    ident += "_"
                layer["id"] = ident
                ids.add(ident)
            height = max(0.1, flow["h"] * weight / sum(weights))
            layer.update(binding=_binding(block), text=block["text"], source_order=order,
                         y=top, h=height, generated_from=slot["id"])
            if is_anchor:
                layer["flow_box"] = flow
            if block["tag"]:
                layer["style"] = deepcopy(styles[block["tag"]])
            new_layers.append(layer)
            top += height
    document["layers"] = new_layers
    return normalize_design(document)


def design_to_source(document):
    document = normalize_design(document)
    title = next((layer["text"] for layer in document["layers"] if layer["binding"] == "title"), "")
    layers = [(index, layer) for index, layer in enumerate(document["layers"])
              if layer["type"] == "text" and (layer["binding"] == "body" or layer["binding"].startswith("tag:"))]
    layers.sort(key=lambda pair: (pair[1].get("source_order", 1000001 + pair[0]), pair[0]))
    parts = []
    for _, layer in layers:
        text = layer["text"]
        if layer["binding"].startswith("tag:"):
            # Empty unused template slots are not extra source blocks.
            if not text and "source_order" not in layer:
                continue
            tag = layer["binding"][4:]
            parts.append(f"[{tag}]{text}[!{tag}]")
        elif text:
            parts.append(text)
    return title, "".join(parts)


def apply_design_layout(document, template, scope="all"):
    """Reflow current, possibly unsaved content without losing extra decorations."""
    current, template = normalize_design(document), normalize_design(template)
    if scope == "background":
        current["background"] = template["background"]
        return current
    if scope not in ("all", "text"):
        raise ValueError("Выберите замену фона, text-layout или всего макета.")
    title, text = design_to_source(current)
    primary = next((layer for layer in current["layers"] if layer["binding"] == "image"), None)
    styles = {**current["tag_styles"], **template["tag_styles"]}
    result = materialize_design(template, dict(title=title, text_content=text, image_path=primary["src"] if primary else ""), styles)
    if scope == "text":
        result["background"] = current["background"]
        result["layers"] = [layer for layer in result["layers"] if layer["type"] == "text"]
        extras = [layer for layer in current["layers"] if layer["type"] == "image" or layer["binding"] == "static"]
    else:
        target = next((layer for layer in result["layers"] if layer["binding"] == "image"), None)
        if primary and target:
            for key in ("src", "original_src", "background_removed", "fit"):
                target[key] = primary.get(key, target.get(key))
        extras = [layer for layer in current["layers"] if layer["binding"] == "static" or (layer["binding"] == "image" and not target)]
    for layer in extras:
        if any(existing == layer for existing in result["layers"]):
            continue
        layer = deepcopy(layer)
        used = {item["id"] for item in result["layers"]}
        while layer["id"] in used:
            layer["id"] = "kept_" + layer["id"][-85:]
        result["layers"].append(layer)
    return normalize_design(result)


def attach_document_images(document, paths):
    """Place all images associated with this DOCX slide into its image area."""
    document = normalize_design(document)
    if not paths:
        return document
    slots = [layer for layer in document["layers"] if layer["type"] == "image" and layer["binding"] == "image"]
    area = slots[0] if slots else dict(x=60, y=30, w=34, h=60)
    if len(paths) > len(slots):
        document["layers"] = [layer for layer in document["layers"] if layer not in slots]
        columns = 1 if len(paths) == 1 else 2
        rows = math.ceil(len(paths) / columns)
        for index, path in enumerate(paths):
            document["layers"].append(dict(id=f"docx_{index}_{len(document['layers'])}", type="image",
                binding="image" if index == 0 else "static", src=_path_to_url(path), fit="contain",
                x=area["x"] + (index % columns)*area["w"]/columns,
                y=area["y"] + (index // columns)*area["h"]/rows,
                w=area["w"]/columns, h=area["h"]/rows))
    else:
        for slot, path in zip(slots, paths):
            slot.update(src=_path_to_url(path), fit="contain")
    return normalize_design(document)


def _resolve_media(url):
    if not url:
        return None
    _media_url(url)
    from . import web
    if url.startswith("/media/uploads/"):
        directory = Path(web.UPLOAD_DIR)
    elif url.startswith("/media/generated/"):
        directory = Path(web.GENERATED_DIR)
    else:
        directory = Path(__file__).resolve().parent / "static" / "backgrounds"
    target = directory / url.rsplit("/", 1)[1]
    if not target.is_file():
        raise ValueError(f"Изображение недоступно: {target.name}")
    return target


def _rgb(value):
    return RGBColor.from_string(value.lstrip("#"))


def _add_picture_cover(slide, path, x, y, w, h):
    picture = slide.shapes.add_picture(str(path), x, y, width=w, height=h)
    with Image.open(path) as image:
        image_ratio = image.width / image.height
    box_ratio = w / h
    if image_ratio > box_ratio:
        picture.crop_left = picture.crop_right = (1 - box_ratio / image_ratio) / 2
    elif image_ratio < box_ratio:
        picture.crop_top = picture.crop_bottom = (1 - image_ratio / box_ratio) / 2
    return picture


def render_design_pptx(prs, document):
    document = normalize_design(document)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = _rgb(document["background"]["color"])
    background = _resolve_media(document["background"]["image"])
    if background:
        _add_picture_cover(slide, background, 0, 0, prs.slide_width, prs.slide_height)
    for layer in document["layers"]:
        x, y = int(prs.slide_width * layer["x"] / 100), int(prs.slide_height * layer["y"] / 100)
        w, h = int(prs.slide_width * layer["w"] / 100), int(prs.slide_height * layer["h"] / 100)
        if layer["type"] == "image":
            image = _resolve_media(layer["src"])
            if image:
                if layer.get("fit") == "contain":
                    with Image.open(image) as source:
                        scale = min(w/source.width, h/source.height)
                        iw, ih = int(source.width*scale), int(source.height*scale)
                    slide.shapes.add_picture(str(image), x+(w-iw)//2, y+(h-ih)//2, width=iw, height=ih)
                else:
                    _add_picture_cover(slide, image, x, y, w, h)
            continue
        shape = slide.shapes.add_textbox(x, y, w, h)
        shape.name = layer["id"]
        style, frame = layer["style"], shape.text_frame
        frame.clear()
        frame.word_wrap = True
        frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
        if style["background"] != "transparent":
            shape.fill.solid()
            shape.fill.fore_color.rgb = _rgb(style["background"])
        else:
            shape.fill.background()
        for index, line in enumerate(layer["text"].split("\n")):
            paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
            paragraph.text = line.rstrip("\r")
            paragraph.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER,
                                   "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}[style["align"]]
            paragraph.space_before = paragraph.space_after = Pt(0)
            paragraph.line_spacing = 1.15
            for font in [paragraph.font, *(run.font for run in paragraph.runs)]:
                font.name = style["font_family"]
                font.size = Pt(style["font_size"])
                font.bold = style["bold"]
                font.italic = style["italic"]
                font.underline = style["underline"]
                font.color.rgb = _rgb(style["color"])
    return slide
