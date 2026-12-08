from copy import deepcopy
from io import BytesIO

import pytest
from bs4 import BeautifulSoup
from PIL import Image
from pptx import Presentation as PowerPoint


def style(**changes):
    return {
        "font_family": "Arial", "font_size": 18, "bold": False,
        "italic": False, "underline": False, "color": "#202A38",
        "background": "transparent", "align": "left", **changes,
    }


def template():
    return {
        "version": 1,
        "background": {"color": "#FFFFFF", "image": ""},
        "tag_styles": {"код": style(font_family="Consolas", font_size=23, bold=True, color="#124ABC")},
        "layers": [
            {"id": "title", "type": "text", "binding": "title", "x": 5, "y": 5, "w": 90, "h": 15,
             "text": "Заголовок", "style": style(font_size=32, bold=True)},
            {"id": "body", "type": "text", "binding": "body", "x": 5, "y": 25, "w": 40, "h": 55,
             "text": "Текст", "style": style()},
            {"id": "code", "type": "text", "binding": "tag:код", "x": 52, "y": 25, "w": 43, "h": 55,
             "text": "Код", "style": style(font_family="Consolas", font_size=23, bold=True, color="#124ABC")},
        ],
    }


def create_slide(client, **overrides):
    data = {"title": "Проверка конструктора", "source_text": "Обычный текст.", **overrides}
    response = client.post("/presentation/new", data=data, follow_redirects=True)
    assert response.status_code == 200, response.text
    assert response.url.path.endswith("/edit"), response.url
    article = BeautifulSoup(response.text, "html.parser").select_one("article.slide-editor")
    assert article is not None
    return response.url.path.removesuffix("/edit"), int(article["id"].removeprefix("slide-editor-"))


def document(client, slide_id):
    response = client.get(f"/api/slides/{slide_id}/design")
    assert response.status_code == 200, response.text
    return response.json()["document"]


def save_document(client, slide_id, doc):
    response = client.post(f"/api/slides/{slide_id}/design", json={"document": doc})
    assert response.status_code == 200, response.text
    return response.json()["document"]


def upload_image(client):
    stream = BytesIO()
    Image.new("RGB", (120, 80), (90, 140, 220)).save(stream, format="PNG")
    response = client.post("/api/designer/assets", files={"file": ("design.png", stream.getvalue(), "image/png")})
    assert response.status_code == 200, response.text
    return response.json()["url"]


def test_custom_layout_tag_styles_and_pptx_round_trip(admin_client):
    client = admin_client
    doc = template()
    image_url = upload_image(client)
    doc["background"]["image"] = image_url
    doc["layers"].append({"id": "logo", "type": "image", "binding": "static", "src": image_url,
                          "x": 82, "y": 80, "w": 12, "h": 12})
    saved = client.post("/api/layouts", json={"name": "Мой макет с кодом", "document": doc})
    assert saved.status_code == 200, saved.text
    layout = saved.json()
    assert client.get(layout["edit_url"]).status_code == 200
    assert "Мой макет с кодом" in client.get("/layouts").text
    assert layout["key"] in client.get("/presentation/new").text

    code = "for i in range(3):\n    print(i)"
    url, slide_id = create_slide(client, layout_name=layout["key"], source_text=f"Описание.\n[код]{code}[!код]")
    resolved = document(client, slide_id)
    code_layer = next(item for item in resolved["layers"] if item["binding"] == "tag:код")
    assert code_layer["text"] == code
    assert code_layer["style"]["font_family"] == "Consolas"
    assert code_layer["style"]["font_size"] == 23
    assert len([item for item in resolved["layers"] if item["type"] == "image"]) == 1

    code_layer["text"] = "print('Отредактировано на слайде')"
    code_layer["style"].update(italic=True, underline=True, font_size=26)
    code_layer.update(x=48, w=46)
    result = save_document(client, slide_id, resolved)
    assert document(client, slide_id) == result
    editor = client.get(url + "/edit")
    source_field = BeautifulSoup(editor.text, "html.parser").select_one(f'textarea[name="text_{slide_id}"]')
    assert "[код]print('Отредактировано на слайде')[!код]" in source_field.get_text()
    assert client.get(url + "/preview").status_code == 200

    exported = client.post(url + "/generate")
    assert exported.status_code == 200
    deck = PowerPoint(BytesIO(exported.content))
    code_shape = next(shape for shape in deck.slides[0].shapes
                      if shape.has_text_frame and "Отредактировано" in shape.text)
    paragraph = code_shape.text_frame.paragraphs[0]
    font = paragraph.runs[0].font if paragraph.runs else paragraph.font
    assert font.name == "Consolas"
    assert font.size.pt == 26
    assert font.bold and font.italic and font.underline
    assert str(font.color.rgb) == "124ABC"
    assert code_shape.left / deck.slide_width == pytest.approx(.48, abs=.001)
    assert len([shape for shape in deck.slides[0].shapes if hasattr(shape, "image")]) == 2
    assert client.get(url + "/download").content == exported.content


def test_inline_changes_survive_reopen_and_form_edit_and_invalidate_export(admin_client):
    client = admin_client
    url, slide_id = create_slide(client)
    doc = document(client, slide_id)
    title_layer = next(layer for layer in doc["layers"] if layer["binding"] == "title")
    title_layer["text"] = "Новый заголовок"
    title_layer["x"] = 11
    body_layer = next(layer for layer in doc["layers"] if layer["binding"] == "body")
    body_layer["text"] = "Изменено прямо в предпросмотре."
    doc["layers"].append({"id": "annotation", "type": "text", "binding": "static", "text": "Примечание",
                          "x": 6, "y": 90, "w": 60, "h": 8, "style": style(font_size=12)})
    save_document(client, slide_id, doc)
    assert client.post(url + "/generate").status_code == 200

    doc = document(client, slide_id)
    next(layer for layer in doc["layers"] if layer["binding"] == "title")["text"] = "Ещё правка"
    save_document(client, slide_id, doc)
    assert client.get(url + "/download", follow_redirects=False).status_code == 303
    response = client.post(url + "/edit", data={"action": "save_all", f"text_{slide_id}": "Новый исходный текст."})
    assert response.status_code == 200
    reopened = document(client, slide_id)
    assert next(layer for layer in reopened["layers"] if layer["binding"] == "title")["x"] == 11
    assert next(layer for layer in reopened["layers"] if layer["binding"] == "body")["text"] == "Новый исходный текст."
    assert next(layer for layer in reopened["layers"] if layer["id"] == "annotation")["text"] == "Примечание"


def test_configured_tag_applies_to_new_slides(admin_client):
    client = admin_client
    tags = {"пример": style(font_family="Verdana", font_size=27, italic=True, color="#AB1234")}
    response = client.post("/api/designer/tags", json={"tag_styles": tags})
    assert response.status_code == 200, response.text
    assert client.get("/api/designer/tags").json()["tag_styles"]["пример"]["font_size"] == 27
    _, slide_id = create_slide(client, source_text="До блока. [пример]Особый фрагмент[!пример] После блока.")
    doc = document(client, slide_id)
    block = next(layer for layer in doc["layers"] if layer["binding"] == "tag:пример")
    assert block["text"] == "Особый фрагмент"
    assert block["style"]["font_family"] == "Verdana"
    assert block["style"]["font_size"] == 27
    assert block["style"]["italic"] is True


def test_design_endpoints_require_ownership(admin_client):
    client = admin_client
    _, slide_id = create_slide(client)
    doc = document(client, slide_id)
    layout = client.post("/api/layouts", json={"name": "Чужой макет", "document": template()}).json()

    async def add_user():
        from app.database import AsyncSessionLocal
        from app.models import User
        async with AsyncSessionLocal() as db:
            user = User(email="other@example.com", role="USER", status="CONFIRMED", is_active=True)
            user.set_password("test123")
            db.add(user)
            await db.commit()

    client.portal.call(add_user)
    client.get("/logout")
    client.post("/login", data={"email": "other@example.com", "password": "test123"})
    assert client.get(f"/api/slides/{slide_id}/design").status_code in (403, 404)
    assert client.post(f"/api/slides/{slide_id}/design", json={"document": doc}).status_code in (403, 404)
    assert client.post(f'/api/layouts/{layout["id"]}', json={"name": "Изменение", "document": template()}).status_code in (403, 404)
    assert "Чужой макет" not in client.get("/layouts").text


def test_invalid_image_and_unsafe_asset_paths_are_rejected(admin_client):
    client = admin_client
    response = client.post("/api/designer/assets", files={"file": ("bad.png", b"not an image", "image/png")})
    assert response.status_code in (400, 422)
    unsafe = template()
    unsafe["background"]["image"] = "/media/uploads/../../.env"
    response = client.post("/api/layouts", json={"name": "Неверный фон", "document": unsafe})
    assert response.status_code in (400, 422)


def test_nested_tags_show_validation_instead_of_server_error(admin_client):
    response = admin_client.post("/presentation/new", data={
        "title": "Вложенные теги", "source_text": "[код]outer [код]inner[!код][!код]", "auto_structure": "on",
    })
    assert response.status_code == 200
    assert response.url.path == "/presentation/new"
    assert "Проверьте разметку тегов" in response.text
