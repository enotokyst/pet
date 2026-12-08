"""Authenticated HTTP endpoints for custom layouts, slide designs and tag styles."""

import io
import json
import warnings
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from . import web
from .database import get_db
from .designs import normalize_design, normalize_tag_styles
from .designs import apply_design_layout, _resolve_media
from .image_processing import remove_image_background
from .design_store import (
    available_layouts,
    save_slide_document,
    slide_document,
    user_tag_styles,
    validate_design_assets,
)
from .models import DesignerPreferences, Layout, Presentation, Slide
from .services import DEFAULT_LAYOUT, get_layout_presets

router = APIRouter()
MAX_DESIGN_BYTES = 2 * 1024 * 1024
MAX_IMAGE_PIXELS = 32_000_000


async def _body(request):
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > MAX_DESIGN_BYTES:
            raise HTTPException(413, "Документ слишком большой (максимум 2 МБ).")
    try:
        body = json.loads(content)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(400, "Некорректный JSON.")
    if not isinstance(body, dict):
        raise HTTPException(422, "Ожидается JSON-объект.")
    return body


async def _slide(db, user, slide_id):
    slide = await db.get(Slide, slide_id)
    if slide is None:
        raise HTTPException(404, "Слайд не найден.")
    presentation = await db.get(Presentation, slide.presentation_id)
    if presentation is None:
        raise HTTPException(404, "Презентация не найдена.")
    if presentation.user_id != user.id and not user.is_admin():
        raise HTTPException(403, "Нет доступа к этому слайду.")
    return slide, presentation


async def _layout(db, user, layout_id):
    layout = await db.get(Layout, layout_id)
    if layout is None:
        raise HTTPException(404, "Подложка не найдена.")
    if layout.owner_id != user.id and not user.is_admin():
        raise HTTPException(403, "Нет доступа к этой подложке.")
    return layout


def _config(*, mode, document, name, save_url, back_url, **ids):
    return dict(mode=mode, document=document, name=name, save_url=save_url,
                back_url=back_url, upload_url="/api/designer/assets",
                tag_styles_url="/api/designer/tags", **ids)


@router.get("/layouts", name="layouts")
async def layouts_page(request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    available = await available_layouts(db, user)
    custom = []
    presets = {}
    for key, item in available.items():
        if key.startswith("custom_"):
            layout_id = int(key.removeprefix("custom_"))
            custom.append(dict(id=layout_id, key=key, name=item["name"],
                               description=item["description"], document=item["design"],
                               edit_url=f"/layouts/{layout_id}/edit", owner_id=item["owner_id"],
                               can_edit=item["can_edit"], is_public=item["is_public"], popularity=item["popularity"]))
        else:
            presets[key] = dict(item, document=item["design"])
    view = request.query_params.get("view", "all")
    if view == "mine":
        custom = [item for item in custom if item["owner_id"] == user.id]
    elif view == "public":
        custom = [item for item in custom if item["is_public"]]
    sort = request.query_params.get("sort", "popular")
    if sort == "new":
        custom.sort(key=lambda item: item["id"], reverse=True)
    return web.render(request, "layouts.html", current_user=user, layouts=custom,
                      presets=presets, default_layout=DEFAULT_LAYOUT, library_view=view, library_sort=sort)


@router.get("/layouts/new", name="new_layout")
async def new_layout_page(request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    layouts = await available_layouts(db, user)
    key = request.query_params.get("preset", DEFAULT_LAYOUT)
    preset = layouts.get(key, layouts[DEFAULT_LAYOUT])
    config = _config(mode="layout", document=preset["design"], name="Новая подложка",
                     save_url="/api/layouts", back_url="/layouts")
    config["layouts"] = {key: item["name"] for key, item in layouts.items()}
    return web.render(request, "designer.html", current_user=user, designer_config=config)


@router.get("/layouts/{layout_id}/edit", name="edit_layout")
async def edit_layout_page(layout_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    layout = await _layout(db, user, layout_id)
    config = _config(mode="layout", document=normalize_design(json.loads(layout.structure_json)),
                     name=layout.name, save_url=f"/api/layouts/{layout.id}",
                     back_url="/layouts", layout_id=layout.id)
    config["is_public"] = layout.is_public
    config["layouts"] = {key: item["name"] for key, item in (await available_layouts(db, user)).items()}
    return web.render(request, "designer.html", current_user=user, designer_config=config)


@router.get("/slide/{slide_id}/designer", name="slide_designer")
async def slide_designer_page(slide_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    slide, presentation = await _slide(db, user, slide_id)
    config = _config(mode="slide", document=await slide_document(db, user, slide),
                     name=slide.title, save_url=f"/api/slides/{slide.id}/design",
                     back_url=f"/presentation/{presentation.id}/preview", slide_id=slide.id)
    config["layouts"] = {key: item["name"] for key, item in (await available_layouts(db, user)).items()}
    config["layout_key"] = slide.layout_name
    return web.render(request, "designer.html", current_user=user, designer_config=config)


@router.post("/api/designer/apply-layout")
async def apply_layout_api(request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    body = await _body(request)
    layouts = await available_layouts(db, user)
    if body.get("layout_key") not in layouts:
        raise HTTPException(422, "Подложка не найдена.")
    try:
        current = normalize_design(body.get("document"))
        await validate_design_assets(db, user, current)
        document = apply_design_layout(current, layouts[body["layout_key"]]["design"], body.get("scope", "all"))
        return {"document": document}
    except ValueError as exc:
        raise HTTPException(422, str(exc))


async def _save_layout(request, db, user, layout=None):
    body = await _body(request)
    name = body.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise HTTPException(422, "Название подложки должно содержать от 1 до 100 символов.")
    is_public = body.get("is_public", layout.is_public if layout else False)
    if not isinstance(is_public, bool):
        raise HTTPException(422, "Видимость подложки должна быть true или false.")
    try:
        if "document" not in body:
            raise ValueError("Укажите документ подложки.")
        document = normalize_design(body["document"])
        await validate_design_assets(db, user, document, layout.owner_id if layout else user.id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    if layout is None:
        layout = Layout(owner_id=user.id, is_public=False)
        db.add(layout)
    layout.name = name.strip()
    layout.is_public = is_public
    layout.structure_json = json.dumps(document, ensure_ascii=False, allow_nan=False)
    await db.commit()
    return dict(id=layout.id, key=f"custom_{layout.id}", name=layout.name,
                document=document, is_public=layout.is_public, edit_url=f"/layouts/{layout.id}/edit")


@router.post("/api/layouts", name="create_layout_api")
async def create_layout(request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    return await _save_layout(request, db, user)


@router.post("/api/layouts/{layout_id}", name="save_layout_api")
async def update_layout(layout_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    layout = await _layout(db, user, layout_id)
    return await _save_layout(request, db, user, layout)


@router.get("/api/slides/{slide_id}/design", name="slide_design_api")
async def read_slide_design(slide_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    slide, _ = await _slide(db, user, slide_id)
    return {"document": await slide_document(db, user, slide)}


@router.post("/api/slides/{slide_id}/design", name="save_slide_design_api")
async def update_slide_design(slide_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    slide, _ = await _slide(db, user, slide_id)
    body = await _body(request)
    if "layout_key" in body and body["layout_key"] != slide.layout_name:
        if body["layout_key"] not in await available_layouts(db, user):
            raise HTTPException(422, "Подложка не найдена.")
        slide.layout_name = body["layout_key"]
    try:
        if "document" not in body:
            raise ValueError("Укажите документ слайда.")
        document = await save_slide_document(db, user, slide, body["document"])
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    await db.commit()
    return {"document": document, "saved": True}


@router.get("/api/designer/tags", name="designer_tags_api")
async def read_tag_styles(request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    return {"tag_styles": await user_tag_styles(db, user)}


@router.post("/api/designer/tags", name="save_designer_tags_api")
async def update_tag_styles(request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    body = await _body(request)
    try:
        if not isinstance(body.get("tag_styles"), dict):
            raise ValueError("Укажите стили тегов как JSON-объект.")
        styles = normalize_tag_styles(body["tag_styles"])
    except (ValueError, TypeError) as exc:
        raise HTTPException(422, str(exc))
    preferences = await db.get(DesignerPreferences, user.id)
    if preferences is None:
        preferences = DesignerPreferences(user_id=user.id)
        db.add(preferences)
    preferences.tag_styles_json = json.dumps(styles, ensure_ascii=False, allow_nan=False)
    await db.commit()
    return {"tag_styles": styles}


def _store_image(data, path):
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as source:
            if source.format not in {"PNG", "JPEG", "WEBP"}:
                raise ValueError("Поддерживаются только PNG, JPEG и WebP.")
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise ValueError("Размер изображения не должен превышать 32 млн пикселей.")
            source.load()
            image = ImageOps.exif_transpose(source)
            image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in source.info else "RGB")
            path.parent.mkdir(parents=True, exist_ok=True)
            # Re-encode actual pixels; never preserve source metadata or embedded content.
            image.save(path, "PNG")
            return image.width, image.height


@router.post("/api/designer/assets", name="designer_assets_api")
async def upload_designer_asset(request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    form = await request.form(max_files=1, max_fields=1)
    file = form.get("file")
    if not isinstance(file, UploadFile):
        raise HTTPException(422, "Выберите изображение для загрузки.")
    try:
        data = await file.read(web.MAX_UPLOAD_BYTES + 1)
    finally:
        await file.close()
    if len(data) > web.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Размер изображения не должен превышать 16 МБ.")
    filename = f"designer_{user.id}_{uuid4().hex}.png"
    path = web.UPLOAD_DIR / filename
    try:
        width, height = await anyio.to_thread.run_sync(_store_image, data, path)
    except (ValueError, UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        path.unlink(missing_ok=True)
        message = str(exc) if isinstance(exc, ValueError) else "Не удалось открыть изображение. Используйте PNG, JPEG или WebP."
        raise HTTPException(422, message)
    original_url = f"/media/uploads/{filename}"
    if str(form.get("remove_background", "false")).lower() in {"true", "1", "on"}:
        filename = f"designer_{user.id}_{uuid4().hex}.png"
        try:
            await anyio.to_thread.run_sync(remove_image_background, path, web.UPLOAD_DIR / filename)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
    return {"url": f"/media/uploads/{filename}", "original_url": original_url, "width": width, "height": height}


@router.post("/api/designer/remove-background")
async def remove_background_api(request: Request, db: AsyncSession = Depends(get_db)):
    user = await web.require_user(request, db)
    body = await _body(request)
    try:
        document = normalize_design({"layers":[{"id":"source", "type":"image", "src":body.get("src", "")} ]})
        await validate_design_assets(db, user, document)
        source = _resolve_media(document["layers"][0]["src"])
        if source is None:
            raise ValueError("Сначала выберите изображение.")
        filename = f"designer_{user.id}_{uuid4().hex}.png"
        await anyio.to_thread.run_sync(remove_image_background, source, web.UPLOAD_DIR / filename)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"url":f"/media/uploads/{filename}", "original_url":body["src"]}
