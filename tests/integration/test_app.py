from io import BytesIO

from bs4 import BeautifulSoup
from docx import Document
from PIL import Image
from pptx import Presentation as PowerPoint


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_home(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "PresentAI" in response.text


def test_registration_stays_pending(client):
    response = client.post(
        "/register", data={"email": "new-user@example.com", "password": "123456"},
        follow_redirects=True,
    )
    assert response.status_code == 200
    login = client.post(
        "/login", data={"email": "new-user@example.com", "password": "123456"},
        follow_redirects=True,
    )
    assert "ещё не подтверждён" in login.text


def assert_preview_image(client, preview):
    image = BeautifulSoup(preview.text, "html.parser").select_one("img.slide-live-image")
    assert image is not None, "The preview must include the chosen image"
    response = client.get(image["src"])
    assert response.status_code == 200, image["src"]
    assert response.headers["content-type"].startswith("image/")
    return response.content


def test_admin_can_create_edit_preview_and_export_text(admin_client):
    client = admin_client
    page = client.get("/presentation/new")
    assert page.status_code == 200
    form = BeautifulSoup(page.text, "html.parser")
    assert len(form.select('input[name="layout_name"]')) > 1
    assert "/static/backgrounds/" in page.text
    created = client.post(
        "/presentation/new",
        data={
            "title": "Проверка создания",
            "source_text": "Первый тезис о космосе. Второй тезис об исследовании планет.",
            "auto_structure": "on", "layout_name": "aurora_split", "style": "layout_presets",
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert created.url.path.endswith("/edit")
    editor = BeautifulSoup(created.text, "html.parser")
    slides = editor.select("article.slide-editor")
    assert len(slides) > 1, "Admin auto-structure should create multiple editable slides"
    assert "Первый тезис о космосе." in created.text
    edit_url = created.url.path
    presentation_url = edit_url.removesuffix("/edit")
    slide_id = slides[0]["id"].removeprefix("slide-editor-")
    updated = client.post(
        edit_url,
        data={
            "action": "save_all", "presentation_title": "Обновлённая презентация",
            f"title_{slide_id}": "Новый заголовок",
            f"text_{slide_id}": "Проверенный текст после редактирования.",
            f"layout_{slide_id}": "tech_grid",
        },
        follow_redirects=True,
    )
    assert updated.status_code == 200
    assert "Изменения сохранены" in updated.text
    illustrated = client.post(
        f"/slide/{slide_id}/image",
        data={"image_source_mode": "generate", "prompt": "A blue planet", "image_style": "minimal"},
        follow_redirects=True,
    )
    assert illustrated.status_code == 200
    preview = client.get(presentation_url + "/preview")
    assert preview.status_code == 200
    assert "Новый заголовок" in preview.text
    assert "Проверенный текст после редактирования." in preview.text
    assert "tech_grid.png" in preview.text
    assert_preview_image(client, preview)
    exported = client.post(presentation_url + "/generate")
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    deck = PowerPoint(BytesIO(exported.content))
    assert len(deck.slides) == len(slides)
    first_slide_text = "\n".join(shape.text for shape in deck.slides[0].shapes if shape.has_text_frame)
    assert "Новый заголовок" in first_slide_text
    assert "Проверенный текст после редактирования." in first_slide_text
    assert len([shape for shape in deck.slides[0].shapes if hasattr(shape, "image")]) >= 2
    downloaded = client.get(presentation_url + "/download")
    assert downloaded.status_code == 200
    assert downloaded.content == exported.content


def test_docx_text_and_embedded_image_reach_preview_and_powerpoint(admin_client, tmp_path):
    client = admin_client
    image_bytes = BytesIO()
    Image.new("RGB", (80, 50), (35, 125, 210)).save(image_bytes, format="PNG")
    source_image = image_bytes.getvalue()
    image_bytes.seek(0)
    document = Document()
    document.add_paragraph("Материалы из документа Word.")
    document.add_picture(image_bytes)
    document_bytes = BytesIO()
    document.save(document_bytes)
    created = client.post(
        "/presentation/new", data={"title": "Из DOCX", "layout_name": "aurora_split"},
        files={"docx_file": (
            "source.docx", document_bytes.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )},
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert created.url.path.endswith("/edit")
    assert "Материалы из документа Word." in created.text
    editor = BeautifulSoup(created.text, "html.parser")
    image_form = editor.select_one("form.image-source-card")
    choice = image_form.select_one('input[name="docx_image_path"]')
    assert choice is not None, "Images from the DOCX must be offered for selection"
    thumbnail = image_form.select_one(".docx-thumb img")
    thumbnail_response = client.get(thumbnail["src"])
    assert thumbnail_response.status_code == 200
    assert thumbnail_response.content == source_image
    assert any((tmp_path / "uploads").glob("*.docx"))
    selected = client.post(
        image_form["action"],
        data={"image_source_mode": "docx", "docx_image_path": choice["value"]},
        follow_redirects=True,
    )
    assert selected.status_code == 200
    presentation_url = created.url.path.removesuffix("/edit")
    preview = client.get(presentation_url + "/preview")
    assert preview.status_code == 200
    assert "Материалы из документа Word." in preview.text
    assert assert_preview_image(client, preview) == source_image
    exported = client.post(presentation_url + "/generate")
    assert exported.status_code == 200
    deck = PowerPoint(BytesIO(exported.content))
    assert len(deck.slides) == 1
    pictures = [shape.image.blob for shape in deck.slides[0].shapes if hasattr(shape, "image")]
    assert source_image in pictures, "PowerPoint must embed the DOCX image selected in the editor"
    assert any((tmp_path / "generated").glob("*.pptx"))
