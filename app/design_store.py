"""Designer persistence. Helpers flush when needed, but never commit transactions."""

import json
from copy import deepcopy
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func, or_, select

from . import web
from .designs import (
    apply_design_layout,
    design_from_preset,
    design_to_source,
    materialize_design,
    normalize_design,
    normalize_tag_styles,
)
from .models import DesignerPreferences, GeneratedImage, Layout, LayoutUse, Presentation, Slide, SlideDesign, now_utc
from .services import DEFAULT_LAYOUT, get_layout_presets


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


async def user_tag_styles(db, user):
    preferences = await db.get(DesignerPreferences, user.id)
    if preferences:
        try:
            return normalize_tag_styles(json.loads(preferences.tag_styles_json))
        except (ValueError, TypeError):
            pass
    return normalize_tag_styles({})


def _legacy_layout(document, name):
    """Keep existing layout cards usable while all slide views use the full design."""
    base = deepcopy(get_layout_presets()[DEFAULT_LAYOUT])
    base.update(name=name, description="Собственная подложка", design=document)
    background = document.get("background", {})
    image = background.get("image", "")
    base["background"] = image.removeprefix("/static/backgrounds/") if image.startswith("/static/backgrounds/") else ""
    base["background_color"] = background.get("color", "#ffffff")
    for binding in ("title", "body", "image"):
        layer = next((layer for layer in document["layers"] if layer.get("binding") == binding), None)
        if layer:
            geometry = {key: layer[key] for key in ("x", "y", "w", "h")}
            if binding != "image":
                style = layer.get("style", {})
                geometry.update(size=style.get("font_size", 18), align=style.get("align", "left"))
                base["text_color" if binding == "title" else "muted_color"] = style.get("color", "#202A38")
            base[binding] = geometry
    return base


async def available_layouts(db, user):
    presets = deepcopy(get_layout_presets())
    preferences = await user_tag_styles(db, user)
    for preset in presets.values():
        preset["design"] = design_from_preset(preset, preferences)
    usage = select(LayoutUse.layout_id, func.count().label("popularity")).group_by(LayoutUse.layout_id).subquery()
    popularity = func.coalesce(usage.c.popularity, 0)
    layouts = (await db.execute(select(Layout, popularity).outerjoin(usage, usage.c.layout_id == Layout.id)
        .where(or_(Layout.owner_id == user.id, Layout.is_public.is_(True)))
        .order_by(popularity.desc(), Layout.id.desc()))).all()
    for layout, count in layouts:
        try:
            document = normalize_design(json.loads(layout.structure_json))
        except (ValueError, TypeError):
            continue
        item = _legacy_layout(document, layout.name)
        item.update(is_public=layout.is_public, owner_id=layout.owner_id, popularity=count,
                    can_edit=layout.owner_id == user.id or user.is_admin())
        item["description"] = ("Общая подложка" if layout.is_public else "Личная подложка") + f" · Использовали: {count}"
        presets[f"custom_{layout.id}"] = item
    return presets


async def record_layout_use(db, key, user_id):
    if not key.startswith("custom_") or not key[7:].isdigit():
        return
    layout_id = int(key[7:])
    if not await db.get(Layout, layout_id):
        return
    from sqlalchemy.dialects.postgresql import insert
    await db.execute(insert(LayoutUse).values(layout_id=layout_id, user_id=user_id)
                     .on_conflict_do_nothing(index_elements=["layout_id", "user_id"]))


def document_media_references(document):
    refs = {document.get("background", {}).get("image", "")}
    for layer in document.get("layers", []):
        if layer.get("type") == "image":
            refs.update([layer.get("src", ""), layer.get("original_src", "")])
    return refs - {""}


async def _presentation_for_slide(db, user, slide):
    presentation = await db.get(Presentation, slide.presentation_id)
    if presentation is None:
        raise HTTPException(404, "Презентация не найдена.")
    if presentation.user_id != user.id and not user.is_admin():
        raise HTTPException(403, "Нет доступа к этому слайду.")
    return presentation


async def _template_for_slide(db, user, slide, layouts=None):
    layouts = layouts if layouts is not None else await available_layouts(db, user)
    selected = layouts.get(slide.layout_name)
    # Administrators can inspect an owner's presentation without owning its template.
    if selected is None and slide.layout_name.startswith("custom_"):
        suffix = slide.layout_name.removeprefix("custom_")
        if suffix.isdigit():
            layout = await db.get(Layout, int(suffix))
            presentation = await _presentation_for_slide(db, user, slide)
            if layout and layout.owner_id == presentation.user_id:
                return normalize_design(json.loads(layout.structure_json))
    selected = selected or layouts.get(DEFAULT_LAYOUT) or get_layout_presets()[DEFAULT_LAYOUT]
    preferences = await user_tag_styles(db, user)
    return deepcopy(selected["design"]) if "design" in selected else design_from_preset(selected, preferences)


async def slide_document(db, user, slide, layouts=None):
    await _presentation_for_slide(db, user, slide)
    saved = await db.get(SlideDesign, slide.id)
    if saved:
        return normalize_design(json.loads(saved.document_json))
    template = await _template_for_slide(db, user, slide, layouts)
    return materialize_design(template, slide, template.get("tag_styles"))


async def presentation_documents(db, user, presentation, layouts=None):
    if presentation.user_id != user.id and not user.is_admin():
        raise HTTPException(403, "Нет доступа к этой презентации.")
    layouts = layouts if layouts is not None else await available_layouts(db, user)
    slides = (await db.execute(select(Slide).where(Slide.presentation_id == presentation.id).order_by(Slide.position))).scalars().all()
    return {slide.id: await slide_document(db, user, slide, layouts) for slide in slides}


def _url_for_existing_media(value):
    if not value:
        return None
    if str(value).startswith(("/media/uploads/", "/media/generated/")):
        return str(value)
    path = Path(value).resolve()
    for kind, base in (("uploads", web.UPLOAD_DIR), ("generated", web.GENERATED_DIR)):
        if path.parent == Path(base).resolve():
            return f"/media/{kind}/{path.name}"
    return None


async def validate_design_assets(db, user, document, owner_id=None):
    """Allow only existing static assets and images belonging to this editor/owner."""
    references = {document.get("background", {}).get("image", "")}
    references.update(layer.get("src", "") for layer in document.get("layers", []) if layer.get("type") == "image")
    references.update(layer.get("original_src", "") for layer in document.get("layers", []) if layer.get("type") == "image")
    references.discard("")
    if not references:
        return
    owner_ids = {user.id}
    if owner_id is not None and user.is_admin():
        owner_ids.add(owner_id)
    allowed = set()
    # Public templates grant access to their bundled assets. Existing owned
    # snapshots keep those rights after the author makes a template private.
    library_documents = (await db.execute(select(Layout.structure_json).where(
        or_(Layout.is_public.is_(True), Layout.owner_id.in_(owner_ids))))).scalars()
    saved_documents = (await db.execute(select(SlideDesign.document_json).join(Slide).join(Presentation)
        .where(Presentation.user_id.in_(owner_ids)))).scalars()
    for raw in list(library_documents) + list(saved_documents):
        try:
            allowed.update(document_media_references(normalize_design(json.loads(raw))))
        except (ValueError, TypeError):
            continue
    images = (await db.execute(select(GeneratedImage.url).where(GeneratedImage.user_id.in_(owner_ids)))).scalars()
    slides = (await db.execute(select(Slide.image_path).join(Presentation).where(Presentation.user_id.in_(owner_ids)))).scalars()
    presentations = (await db.execute(select(Presentation).where(Presentation.user_id.in_(owner_ids)))).scalars()
    for value in list(images) + list(slides):
        url = _url_for_existing_media(value)
        if url:
            allowed.add(url)
    for presentation in presentations:
        for value in presentation.get_docx_images():
            url = _url_for_existing_media(value)
            if url:
                allowed.add(url)
    for reference in references:
        if reference.startswith("/static/backgrounds/"):
            base = web.BASE_DIR / "app" / "static" / "backgrounds"
            filename = reference.removeprefix("/static/backgrounds/")
        elif reference.startswith(("/media/uploads/", "/media/generated/")):
            _, _, kind, filename = reference.split("/", 3)
            base = web.UPLOAD_DIR if kind == "uploads" else web.GENERATED_DIR
            own_upload = kind == "uploads" and any(filename.startswith(f"designer_{uid}_") for uid in owner_ids)
            if reference not in allowed and not own_upload:
                raise ValueError("Изображение не принадлежит текущему пользователю.")
        else:
            raise ValueError("Недопустимый адрес изображения.")
        target = (Path(base) / filename).resolve()
        if target.parent != Path(base).resolve() or not target.is_file():
            raise ValueError("Файл изображения не найден.")


async def save_slide_document(db, user, slide, document):
    presentation = await _presentation_for_slide(db, user, slide)
    document = normalize_design(document)
    await validate_design_assets(db, user, document, presentation.user_id)
    title, source = design_to_source(document)
    if len(title) > 255:
        raise ValueError("Заголовок слайда не должен превышать 255 символов.")
    stored = await db.get(SlideDesign, slide.id)
    if stored is None:
        stored = SlideDesign(slide_id=slide.id)
        db.add(stored)
    stored.document_json = _json(document)
    slide.title, slide.text_content = title, source
    primary_image = next((layer for layer in document["layers"]
                          if layer["type"] == "image" and layer.get("binding") == "image"), None)
    if primary_image is not None:
        # Keep the original form's image source in sync, otherwise a later text
        # change would rebind this slot from its old image_path and lose edits.
        reference = primary_image.get("src", "")
        if reference.startswith("/media/uploads/"):
            slide.image_path = str(web.UPLOAD_DIR / reference.rsplit("/", 1)[1])
        elif reference.startswith("/media/generated/"):
            slide.image_path = str(web.GENERATED_DIR / reference.rsplit("/", 1)[1])
        elif reference.startswith("/static/backgrounds/"):
            slide.image_path = str(web.BASE_DIR / "app" / "static" / "backgrounds" / reference.rsplit("/", 1)[1])
        else:
            slide.image_path = None
        if not reference:
            slide.image_source_mode = "NONE"
    presentation.status, presentation.pptx_path = "DRAFT", None
    presentation.updated_at = now_utc()
    await record_layout_use(db, slide.layout_name, presentation.user_id)
    return document


async def refresh_slide_document(db, user, slide, layouts=None, reset=False):
    """Rebind editable form changes, preserving saved geometry unless layout changed."""
    await _presentation_for_slide(db, user, slide)
    stored = await db.get(SlideDesign, slide.id)
    if reset:
        template = await _template_for_slide(db, user, slide, layouts)
        if stored:
            template = apply_design_layout(json.loads(stored.document_json), template, "all")
    else:
        template = normalize_design(json.loads(stored.document_json)) if stored else await _template_for_slide(db, user, slide, layouts)
    document = materialize_design(template, slide, template.get("tag_styles"))
    return await save_slide_document(db, user, slide, document)
