from uuid import uuid4
import allure
from playwright.sync_api import expect
from .pages import AuthPage, AdminPage, PresentationPage


@allure.title('Регистрация → подтверждение администратором → вход → создание → запись → просмотр')
def test_full_cycle(ui):
    email = f'cycle-{uuid4().hex}@example.test'
    auth = AuthPage(ui)
    auth.register(email, 'cycle-password')
    auth.login('admin@example.com','admin123')
    auth.expect_logged_in()
    AdminPage(ui).confirm(email)
    auth.logout()
    auth.login(email,'cycle-password')
    auth.expect_logged_in()
    editor = PresentationPage(ui)
    editor.create('UI full cycle', 'Initial cycle text')
    editor.edit_text('Final cycle text')
    editor.preview()
    expect(ui.locator('[data-slide-id]').first).to_contain_text('Final cycle text')
