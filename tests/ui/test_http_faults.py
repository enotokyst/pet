import pytest
import allure
from .pages import PresentationPage, DesignerPage


@pytest.mark.parametrize('fault', ['400','401','403','429','500','503','html','disconnect'])
def test_failed_save_keeps_changes_and_allows_retry(logged_ui, client, fault):
    editor = PresentationPage(logged_ui)
    editor.create('Fault injection','Original text')
    editor.designer()
    designer = DesignerPage(logged_ui)
    slide_id = logged_ui.url.split('/slide/')[1].split('/')[0]
    api_path = f'/api/slides/{slide_id}/design'
    cookie = '; '.join(f"{c['name']}={c['value']}" for c in logged_ui.context.cookies())
    def stored_document():
        response = client.get(api_path, headers={'Cookie':cookie})
        assert response.status_code == 200
        return response.json()['document']
    before = stored_document()
    designer.change()
    pattern = '**/api/slides/*/design'
    def inject(route):
        if fault == 'disconnect':
            route.abort('failed')
        elif fault == 'html':
            route.fulfill(status=502,content_type='text/html',body='<h1>Bad gateway</h1>')
        else:
            route.fulfill(status=int(fault),json={'detail':'Injected HTTP '+fault})
    # Только ответ браузеру подменён; обработчик сохранения не вызывается.
    logged_ui.route(pattern, inject)
    designer.submit()
    designer.expect_error()
    allure.attach(logged_ui.screenshot(full_page=True),
                  f'Expected error — {fault}', allure.attachment_type.PNG)
    assert stored_document() == before
    # Убираем подмену: повтор должен успешно отправить несохранённые изменения.
    logged_ui.unroute(pattern, inject)
    designer.submit()
    designer.expect_saved()
    assert len(stored_document()['layers']) == len(before['layers']) + 1
