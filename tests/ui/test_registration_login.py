from uuid import uuid4
import re
from playwright.sync_api import expect
from .pages import AuthPage


def test_registration(ui):
    auth = AuthPage(ui)
    email = f'{uuid4().hex}@example.test'
    auth.register(email, 'test-password')
    auth.login(email, 'test-password')
    # Новый аккаунт ещё не имеет права входить до подтверждения.
    expect(ui.get_by_text('Аккаунт ещё не подтверждён администратором.',exact=True)).to_be_visible()
    expect(ui).to_have_url(re.compile('/login$'))


def test_login(ui,account):
    auth = AuthPage(ui)
    auth.login(*account)
    auth.expect_logged_in()


def test_wrong_password(ui,account):
    AuthPage(ui).login(account[0], 'wrong-password')
    expect(ui.get_by_text('Неверный e-mail или пароль.',exact=True)).to_be_visible()


def test_logout(logged_ui):
    AuthPage(logged_ui).logout()
