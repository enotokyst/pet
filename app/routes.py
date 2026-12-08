from functools import partial
from pathlib import Path
from uuid import uuid4

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.datastructures import UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from .database import get_db
from .models import AdminLog, GeneratedImage, Presentation, Slide, SlideDesign, User
from .designs import parse_tagged_text, attach_document_images
from .docx_import import read_docx_slides
from .image_processing import remove_image_background
from .design_store import (
    available_layouts,
    presentation_documents,
    refresh_slide_document,
    save_slide_document,
    user_tag_styles,
)
from .services import (
    DEFAULT_LAYOUT,
    build_pptx,
    extract_docx_images,
    extract_docx_text,
    fetch_bing_image,
    generate_placeholder_image,
    structure_text,
)
from .web import (
    GENERATED_DIR,
    MAX_UPLOAD_BYTES,
    UPLOAD_DIR,
    flash,
    get_current_user,
    redirect,
    render,
    require_admin,
    require_user,
    safe_filename,
)

router = APIRouter()


async def load_presentation(db: AsyncSession, presentation_id: int) -> Presentation | None:
    result = await db.execute(
        select(Presentation)
        .where(Presentation.id == presentation_id)
        .options(selectinload(Presentation.slides))
    )
    return result.scalars().unique().first()


async def load_slide(db: AsyncSession, slide_id: int) -> Slide | None:
    result = await db.execute(
        select(Slide)
        .where(Slide.id == slide_id)
        .options(selectinload(Slide.presentation).selectinload(Presentation.slides))
    )
    return result.scalars().unique().first()


def owns_presentation(user: User, presentation: Presentation) -> bool:
    return presentation.user_id == user.id or user.is_admin()


@router.get("/", name="index")
async def index(request: Request, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(request, db)
    return render(request, "index.html", current_user=user)


@router.get("/health", name="health")
async def health() -> dict:
    return {"status": "ok", "service": "PresentAI FastAPI"}


@router.get("/register", name="register")
async def register_page(request: Request, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(request, db)
    return render(request, "register.html", current_user=user)


@router.post("/register", name="register_submit")
async def register(request: Request, db: AsyncSession = Depends(get_db)):
    form = await request.form()
    email = str(form.get("email", "")).strip().lower()
    password = str(form.get("password", ""))
    if not email or "@" not in email or len(password) < 6:
        flash(request, "Укажите корректный e-mail и пароль не короче 6 символов.", "danger")
        return redirect(str(request.url_for("register")))

    existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if existing:
        flash(request, "Пользователь с таким e-mail уже существует.", "danger")
        return redirect(str(request.url_for("register")))

    user = User(email=email, role="USER", status="NEW", is_active=True)
    user.set_password(password)
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        # Предварительный SELECT не защищает от параллельного INSERT.
        # Обрабатываем только конфликт email, прочие ошибки не скрываем.
        original = exc.orig
        if getattr(original, "sqlstate", None) != "23505" or getattr(
            getattr(original, "diag", None), "constraint_name", None
        ) not in {"users_email_key", "ix_users_email"}:
            raise
        flash(request, "Пользователь с таким e-mail уже существует.", "danger")
        return redirect(str(request.url_for("register")))
    flash(request, "Регистрация завершена. Аккаунт ожидает подтверждения администратором.", "success")
    return redirect(str(request.url_for("login")))


@router.get("/login", name="login")
async def login_page(request: Request, db: AsyncSession = Depends(get_db)):
    user = await get_current_user(request, db)
    return render(request, "login.html", current_user=user)


@router.post("/login", name="login_submit")
async def login(request: Request, db: AsyncSession = Depends(get_db)):
    form = await request.form()
    email = str(form.get("email", "")).strip().lower()
    password = str(form.get("password", ""))
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()

    if not user or not user.check_password(password):
        flash(request, "Неверный e-mail или пароль.", "danger")
        return redirect(str(request.url_for("login")))
    if user.status == "NEW":
        flash(request, "Аккаунт ещё не подтверждён администратором.", "warning")
        return redirect(str(request.url_for("login")))
    if user.status in {"BLOCKED", "DELETED"} or not user.is_active:
        flash(request, "Аккаунт недоступен.", "danger")
        return redirect(str(request.url_for("login")))

    request.session["user_id"] = user.id
    return redirect(str(request.url_for("dashboard")))


@router.get("/logout", name="logout")
async def logout(request: Request):
    request.session.clear()
    return redirect(str(request.url_for("index")))


@router.get("/media/{kind}/{filename:path}", name="media")
async def media(kind: str, filename: str, request: Request, db: AsyncSession = Depends(get_db)):
    await require_user(request, db)
    if kind not in {"generated", "uploads"}:
        raise HTTPException(status_code=404)
    base = GENERATED_DIR if kind == "generated" else UPLOAD_DIR
    safe_path = (base / Path(filename).name).resolve()
    if safe_path.parent != base.resolve() or not safe_path.exists():
        raise HTTPException(status_code=404)
    return FileResponse(safe_path)


@router.get("/dashboard", name="dashboard")
async def dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    p_result = await db.execute(
        select(Presentation)
        .where(Presentation.user_id == user.id)
        .options(selectinload(Presentation.slides))
        .order_by(Presentation.updated_at.desc())
    )
    presentations = p_result.scalars().unique().all()
    i_result = await db.execute(
        select(GeneratedImage)
        .where(GeneratedImage.user_id == user.id)
        .order_by(GeneratedImage.created_at.desc())
        .limit(8)
    )
    images = i_result.scalars().all()
    return render(request, "dashboard.html", current_user=user, presentations=presentations, images=images)


@router.get("/presentation/new", name="new_presentation")
async def new_presentation_page(request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    return render(
        request,
        "new_presentation.html",
        current_user=user,
        layout_presets=await available_layouts(db, user),
        default_layout=DEFAULT_LAYOUT,
    )


@router.post("/presentation/new", name="new_presentation_submit")
async def new_presentation(request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    form = await request.form()

    title = str(form.get("title", "")).strip() or "Без названия"
    style = str(form.get("style", "minimal"))
    layouts = await available_layouts(db, user)
    layout_name = str(form.get("layout_name", DEFAULT_LAYOUT))
    if layout_name not in layouts:
        layout_name = DEFAULT_LAYOUT
    source_text = str(form.get("source_text", "")).strip()
    manual_text = source_text
    auto_structure = form.get("auto_structure") == "on"
    tag_styles = {**(await user_tag_styles(db, user)), **layouts[layout_name].get("design", {}).get("tag_styles", {})}
    docx_sections = None

    source_docx_path: Path | None = None
    extracted_docx_images: list[str] = []
    file = form.get("docx_file")
    if isinstance(file, UploadFile) and file.filename:
        if not file.filename.lower().endswith(".docx"):
            flash(request, "Поддерживается загрузка только .docx.", "danger")
            return redirect(str(request.url_for("new_presentation")))
        content = await file.read()
        if len(content) > MAX_UPLOAD_BYTES:
            flash(request, "DOCX превышает лимит 16 МБ.", "danger")
            return redirect(str(request.url_for("new_presentation")))
        filename = f"{uuid4().hex}_{safe_filename(file.filename, 'source.docx')}"
        source_docx_path = UPLOAD_DIR / filename
        await anyio.to_thread.run_sync(source_docx_path.write_bytes, content)
        try:
            docx_sections, extracted_docx_images = await anyio.to_thread.run_sync(partial(
                read_docx_slides, source_docx_path, UPLOAD_DIR,
                auto_structure=auto_structure and user.can_use_ai(), tag_styles=tag_styles))
            doc_text = "\n".join(section["text"] for section in docx_sections)
            source_text = (source_text + "\n" + doc_text).strip()
        except Exception:
            flash(request, "Не удалось прочитать DOCX-файл.", "danger")
            return redirect(str(request.url_for("new_presentation")))

    try:
        parse_tagged_text(source_text, tag_styles)
    except ValueError as exc:
        flash(request, f"Проверьте разметку тегов: {exc}", "danger")
        return redirect(str(request.url_for("new_presentation")))

    if docx_sections is not None:
        chunks = docx_sections
        if manual_text:
            prefix = structure_text(manual_text, tag_styles=tag_styles) if auto_structure and user.can_use_ai() else [{"title":title, "text":manual_text}]
            chunks = [dict(chunk, images=[]) for chunk in prefix] + chunks
    elif auto_structure and user.can_use_ai():
        chunks = await anyio.to_thread.run_sync(partial(structure_text, source_text or title, tag_styles=tag_styles))
    else:
        chunks = [{"title":title, "text":source_text}]
    removed_originals = {}
    if form.get("remove_docx_background") == "on":
        try:
            for chunk in chunks:
                processed = []
                for image_path in chunk.get("images", []):
                    target = UPLOAD_DIR / f"designer_{user.id}_{uuid4().hex}.png"
                    await anyio.to_thread.run_sync(remove_image_background, image_path, target)
                    processed.append(str(target))
                    removed_originals[target.name] = image_path
                chunk["images"] = processed
        except ValueError as exc:
            flash(request, str(exc), "danger")
            return redirect(str(request.url_for("new_presentation")))

    presentation = Presentation(
        user_id=user.id,
        title=title,
        style=style,
        status="DRAFT",
        source_docx_path=str(source_docx_path) if source_docx_path else None,
    )
    presentation.set_docx_images(extracted_docx_images)
    db.add(presentation)
    await db.flush()

    for i, chunk in enumerate(chunks, 1):
        images = chunk.get("images", [])
        db.add(Slide(
            presentation_id=presentation.id,
            position=i,
            title=chunk.get("title") or title,
            text_content=chunk["text"],
            layout_name=layout_name,
            image_source_mode="DOCX" if images else "NONE",
            image_path=images[0] if images else None,
        ))

    await db.flush()
    created_presentation = await load_presentation(db, presentation.id)
    try:
        for slide, chunk in zip(created_presentation.slides, chunks):
            document = await refresh_slide_document(db, user, slide, layouts=layouts, reset=True)
            if chunk.get("images"):
                document = attach_document_images(document, chunk["images"])
                for layer in document["layers"]:
                    original = removed_originals.get(layer.get("src", "").rsplit("/", 1)[-1])
                    if original:
                        layer.update(original_src="/media/uploads/"+Path(original).name, background_removed=True, fit="contain")
                await save_slide_document(db, user, slide, document)
    except ValueError as exc:
        await db.rollback()
        flash(request, f"Не удалось создать слайды: {exc}", "danger")
        return redirect(str(request.url_for("new_presentation")))
    await db.commit()
    if extracted_docx_images:
        flash(request, f"Из исходного DOCX извлечено изображений: {len(extracted_docx_images)}.", "success")
    return redirect(str(request.url_for("edit_presentation", presentation_id=presentation.id)))


@router.get("/presentation/{presentation_id}/edit", name="edit_presentation")
async def edit_presentation_page(presentation_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    presentation = await load_presentation(db, presentation_id)
    if not presentation:
        raise HTTPException(status_code=404)
    if not owns_presentation(user, presentation):
        raise HTTPException(status_code=403)
    layouts = await available_layouts(db, user)
    return render(
        request,
        "edit_presentation.html",
        current_user=user,
        presentation=presentation,
        layout_presets=layouts,
        slide_designs=await presentation_documents(db, user, presentation, layouts=layouts),
        default_layout=DEFAULT_LAYOUT,
        presentation_docx_images=presentation.get_docx_images(),
    )


@router.post("/presentation/{presentation_id}/edit", name="edit_presentation_submit")
async def edit_presentation(presentation_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    presentation = await load_presentation(db, presentation_id)
    if not presentation:
        raise HTTPException(status_code=404)
    if not owns_presentation(user, presentation):
        raise HTTPException(status_code=403)

    form = await request.form()
    layouts = await available_layouts(db, user)
    action = str(form.get("action", ""))
    if action == "add_slide":
        next_pos = max((slide.position for slide in presentation.slides), default=0) + 1
        slide = Slide(
            presentation_id=presentation.id,
            position=next_pos,
            title="Новый слайд",
            text_content="",
            layout_name=DEFAULT_LAYOUT,
            image_source_mode="NONE",
        )
        db.add(slide)
        await db.flush()
        await refresh_slide_document(db, user, slide, layouts=layouts, reset=True)
        presentation.status = "DRAFT"
        presentation.pptx_path = None
        await db.commit()
        flash(request, "Слайд добавлен.", "success")
    elif action == "save_all":
        presentation.title = str(form.get("presentation_title", presentation.title)).strip() or presentation.title
        presentation.style = str(form.get("style", presentation.style))
        for slide in presentation.slides:
            old_values = (slide.title, slide.text_content, slide.layout_name)
            slide.title = str(form.get(f"title_{slide.id}", slide.title)).strip()
            slide.text_content = str(form.get(f"text_{slide.id}", slide.text_content))
            requested_layout = str(form.get(f"layout_{slide.id}", slide.layout_name))
            slide.layout_name = requested_layout if requested_layout in layouts or requested_layout == old_values[2] else DEFAULT_LAYOUT
            if old_values != (slide.title, slide.text_content, slide.layout_name):
                try:
                    await refresh_slide_document(db, user, slide, layouts=layouts, reset=old_values[2] != slide.layout_name)
                except ValueError as exc:
                    await db.rollback()
                    flash(request, f"Не удалось сохранить слайд: {exc}", "danger")
                    return redirect(str(request.url_for("edit_presentation", presentation_id=presentation_id)))
        presentation.status = "DRAFT"
        presentation.pptx_path = None
        await db.commit()
        flash(request, "Изменения сохранены.", "success")
    return redirect(str(request.url_for("edit_presentation", presentation_id=presentation.id)))


@router.get("/presentation/{presentation_id}/preview", name="preview_presentation")
async def preview_presentation(presentation_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    presentation = await load_presentation(db, presentation_id)
    if not presentation:
        raise HTTPException(status_code=404)
    if not owns_presentation(user, presentation):
        raise HTTPException(status_code=403)
    layouts = await available_layouts(db, user)
    return render(
        request,
        "preview_presentation.html",
        current_user=user,
        presentation=presentation,
        layout_presets=layouts,
        slide_designs=await presentation_documents(db, user, presentation, layouts=layouts),
        default_layout=DEFAULT_LAYOUT,
    )


@router.post("/slide/{slide_id}/delete", name="delete_slide")
async def delete_slide(slide_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    slide = await load_slide(db, slide_id)
    if not slide:
        raise HTTPException(status_code=404)
    if not owns_presentation(user, slide.presentation):
        raise HTTPException(status_code=403)
    presentation_id = slide.presentation_id
    slide.presentation.status = "DRAFT"
    slide.presentation.pptx_path = None
    await db.execute(delete(SlideDesign).where(SlideDesign.slide_id == slide.id))
    await db.delete(slide)
    await db.commit()
    return redirect(str(request.url_for("edit_presentation", presentation_id=presentation_id)))


@router.post("/slide/{slide_id}/image", name="slide_image")
async def slide_image(slide_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    slide = await load_slide(db, slide_id)
    if not slide:
        raise HTTPException(status_code=404)
    if not owns_presentation(user, slide.presentation):
        raise HTTPException(status_code=403)

    form = await request.form()
    mode = str(form.get("image_source_mode", "generate")).strip().lower()

    if mode == "bing":
        query = str(form.get("bing_query", "")).strip() or slide.title
        path = await anyio.to_thread.run_sync(fetch_bing_image, query, GENERATED_DIR)
        if not path:
            flash(request, "Bing не вернул подходящее изображение. Попробуйте уточнить запрос.", "warning")
            return redirect(str(request.url_for("edit_presentation", presentation_id=slide.presentation_id)))
        db.add(GeneratedImage(
            user_id=user.id,
            prompt=f"Bing: {query}",
            status="READY",
            url=str(path),
            used_in_slide_id=slide.id,
        ))
        slide.image_path = str(path)
        slide.image_source_mode = "BING"
        message = "Изображение получено через Bing и добавлено на слайд."

    elif mode == "generate":
        if not user.can_use_ai():
            flash(request, "Генерация изображений доступна премиум-пользователю.", "warning")
            return redirect(str(request.url_for("edit_presentation", presentation_id=slide.presentation_id)))
        prompt = str(form.get("prompt", "")).strip() or slide.title
        style = str(form.get("image_style", "minimal"))
        path = await anyio.to_thread.run_sync(generate_placeholder_image, prompt, GENERATED_DIR, style)
        db.add(GeneratedImage(
            user_id=user.id,
            prompt=prompt,
            status="READY",
            url=str(path),
            used_in_slide_id=slide.id,
        ))
        slide.image_path = str(path)
        slide.image_source_mode = "GENERATED"
        message = "Сгенерированное изображение добавлено на слайд."

    elif mode == "docx":
        available = slide.presentation.get_docx_images()
        if not available:
            flash(request, "В исходном DOCX не найдено изображений для выбора.", "warning")
            return redirect(str(request.url_for("edit_presentation", presentation_id=slide.presentation_id)))
        requested = str(form.get("docx_image_path", "")).strip()
        chosen = None
        if requested:
            requested_name = Path(requested).name
            chosen = next(
                (candidate for candidate in available if candidate == requested or Path(candidate).name == requested_name),
                None,
            )
        if not chosen:
            chosen = available[max(0, min(len(available) - 1, slide.position - 1))]
        slide.image_path = str(chosen)
        slide.image_source_mode = "DOCX"
        message = "На слайд установлено изображение из исходного DOCX-документа."
    else:
        raise HTTPException(status_code=400, detail="Unknown image source")

    presentation_id = slide.presentation_id
    try:
        original_path = slide.image_path
        remove_background = form.get("remove_image_background") == "on"
        if remove_background:
            target = UPLOAD_DIR / f"designer_{user.id}_{uuid4().hex}.png"
            await anyio.to_thread.run_sync(remove_image_background, original_path, target)
            slide.image_path = str(target)
        image_path = slide.image_path
        document = await refresh_slide_document(db, user, slide)
        if not any(layer["binding"] == "image" for layer in document["layers"]):
            document = attach_document_images(document, [image_path])
        if remove_background:
            for layer in document["layers"]:
                if layer["binding"] == "image":
                    kind = "generated" if Path(original_path).parent == GENERATED_DIR else "uploads"
                    layer.update(original_src=f"/media/{kind}/{Path(original_path).name}", background_removed=True, fit="contain")
        await save_slide_document(db, user, slide, document)
    except ValueError as exc:
        await db.rollback()
        flash(request, f"Не удалось обновить слайд: {exc}", "danger")
        return redirect(str(request.url_for("edit_presentation", presentation_id=presentation_id)))
    slide.presentation.status = "DRAFT"
    slide.presentation.pptx_path = None
    await db.commit()
    flash(request, message, "success")
    return redirect(str(request.url_for("edit_presentation", presentation_id=slide.presentation_id)))


@router.post("/presentation/{presentation_id}/generate", name="generate_presentation")
async def generate_presentation(presentation_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    presentation = await load_presentation(db, presentation_id)
    if not presentation:
        raise HTTPException(status_code=404)
    if not owns_presentation(user, presentation):
        raise HTTPException(status_code=403)
    if not presentation.slides:
        flash(request, "Добавьте хотя бы один слайд.", "danger")
        return redirect(str(request.url_for("edit_presentation", presentation_id=presentation.id)))

    presentation.status = "GENERATING"
    await db.commit()
    out = GENERATED_DIR / f"presentation_{presentation.id}_{uuid4().hex[:8]}.pptx"
    try:
        documents = await presentation_documents(db, user, presentation)
        await anyio.to_thread.run_sync(partial(build_pptx, presentation, out, slide_designs=documents))
        presentation.pptx_path = str(out)
        presentation.status = "READY"
        await db.commit()
    except Exception:
        presentation.status = "DRAFT"
        await db.commit()
        flash(request, "Не удалось собрать PowerPoint-файл.", "danger")
        return redirect(str(request.url_for("edit_presentation", presentation_id=presentation.id)))

    download_name = f"{safe_filename(presentation.title, 'presentation')}.pptx"
    return FileResponse(out, media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation", filename=download_name)


@router.get("/presentation/{presentation_id}/download", name="download_presentation")
async def download_presentation(presentation_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    user = await require_user(request, db)
    presentation = await load_presentation(db, presentation_id)
    if not presentation:
        raise HTTPException(status_code=404)
    if not owns_presentation(user, presentation):
        raise HTTPException(status_code=403)
    if not presentation.pptx_path or not Path(presentation.pptx_path).exists():
        flash(request, "Сначала сформируйте файл презентации.", "warning")
        return redirect(str(request.url_for("edit_presentation", presentation_id=presentation.id)))
    return FileResponse(presentation.pptx_path, filename=f"{safe_filename(presentation.title, 'presentation')}.pptx")


@router.get("/admin", name="admin")
async def admin(request: Request, db: AsyncSession = Depends(get_db)):
    admin_user = await require_admin(request, db)
    users = (await db.execute(select(User).order_by(User.created_at.desc()))).scalars().all()
    logs = (await db.execute(select(AdminLog).order_by(AdminLog.timestamp.desc()).limit(50))).scalars().all()
    return render(request, "admin.html", current_user=admin_user, users=users, logs=logs)


@router.post("/admin/user/{user_id}/action", name="admin_user_action")
async def admin_user_action(user_id: int, request: Request, db: AsyncSession = Depends(get_db)):
    admin_user = await require_admin(request, db)
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404)
    form = await request.form()
    action = str(form.get("action", ""))

    if user.is_superadmin() or user.id == admin_user.id:
        raise HTTPException(403, "Нельзя менять главного администратора или собственные права.")
    if (user.is_admin() or action in {"make_admin", "remove_admin"}) and not admin_user.is_superadmin():
        raise HTTPException(403, "Управлять администраторами может только главный администратор.")
    if user.status == "DELETED":
        raise HTTPException(403, "Удалённый аккаунт нельзя изменять.")

    if action == "make_admin":
        user.role = "ADMIN"
        user.status = "CONFIRMED"
        user.is_active = True
        message = f"Пользователь {user.email} назначен администратором"
    elif action == "remove_admin":
        if user.role != "ADMIN":
            raise HTTPException(400, "Пользователь не является администратором.")
        user.role = "USER"
        message = f"У пользователя {user.email} сняты права администратора"
    elif action == "confirm":
        user.status = "CONFIRMED"
        message = f"Подтверждён пользователь {user.email}"
    elif action == "premium":
        user.role = "PREMIUM"
        user.status = "CONFIRMED"
        message = f"Пользователю {user.email} назначена роль PREMIUM"
    elif action == "user":
        user.role = "USER"
        message = f"Пользователю {user.email} назначена роль USER"
    elif action == "block":
        user.status = "BLOCKED"
        message = f"Пользователь {user.email} заблокирован"
    elif action == "unblock":
        user.status = "CONFIRMED"
        message = f"Пользователь {user.email} разблокирован"
    elif action == "delete":
        user.status = "DELETED"
        user.is_active = False
        message = f"Пользователь {user.email} деактивирован"
    else:
        raise HTTPException(status_code=400)

    db.add(AdminLog(admin_id=admin_user.id, event_type="USER_ACTION", target_id=user.id, message=message))
    await db.commit()
    flash(request, message, "success")
    return redirect(str(request.url_for("admin")))
