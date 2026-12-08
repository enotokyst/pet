import re
import allure
from playwright.sync_api import expect

BASE = 'http://127.0.0.1:18765'


class AuthPage:
    def __init__(self, page):
        self.page = page

    @allure.step('Зарегистрировать отдельного пользователя')
    def register(self, email, password):
        self.page.goto(BASE + '/register')
        self.page.get_by_label('E-mail', exact=True).fill(email)
        self.page.get_by_label('Пароль', exact=True).fill(password)
        self.page.get_by_role('button', name='Создать аккаунт', exact=True).click()
        expect(self.page).to_have_url(re.compile('/login$'))

    @allure.step('Войти через форму')
    def login(self, email, password):
        self.page.goto(BASE + '/login')
        self.page.get_by_label('E-mail', exact=True).fill(email)
        self.page.get_by_label('Пароль', exact=True).fill(password)
        self.page.get_by_role('button', name='Войти', exact=True).click()

    def expect_logged_in(self):
        expect(self.page).to_have_url(re.compile('/dashboard$'))

    def logout(self):
        self.page.goto(BASE + '/logout')
        self.page.goto(BASE + '/dashboard')
        expect(self.page).to_have_url(re.compile('/login$'))


class AdminPage:
    def __init__(self, page):
        self.page = page

    @allure.step('Подтвердить аккаунт в административном интерфейсе')
    def confirm(self, email):
        self.page.goto(BASE + '/admin')
        row = self.page.get_by_role('row').filter(has_text=email)
        row.get_by_role('button', name='Подтвердить', exact=True).click()
        expect(self.page.get_by_role('row').filter(has_text=email)).to_contain_text('CONFIRMED')


class PresentationPage:
    def __init__(self, page):
        self.page = page

    @allure.step('Создать презентацию через UI без нейросетей')
    def create(self, title, text):
        self.page.goto(BASE + '/presentation/new')
        self.page.get_by_label('Название', exact=True).fill(title)
        self.page.get_by_label('Текст', exact=True).fill(text)
        self.page.get_by_role('button', name='Создать черновик', exact=True).click()
        expect(self.page).to_have_url(re.compile(r'/presentation/\d+/edit$'))
        self.edit_url = self.page.url
        return self.edit_url

    @allure.step('Сохранить текст и повторно прочитать редактор')
    def edit_text(self, text):
        self.page.locator('textarea[name^="text_"]').first.fill(text)
        self.page.get_by_role('button', name='Сохранить изменения', exact=True).click()
        expect(self.page.locator('textarea[name^="text_"]').first).to_have_value(text)
        self.page.reload()
        expect(self.page.locator('textarea[name^="text_"]').first).to_have_value(text)

    @allure.step('Открыть предпросмотр')
    def preview(self):
        self.page.goto(self.edit_url.removesuffix('/edit') + '/preview')
        expect(self.page.locator('[data-slide-id]').first).to_be_visible()

    def designer(self):
        self.page.goto(self.edit_url)
        self.page.locator('.editor-design-link').first.click()
        expect(self.page.locator('#save-design')).to_be_visible()


class DesignerPage:
    def __init__(self, page):
        self.page = page
        self.save = page.locator('#save-design')
        self.status = page.locator('#design-status')

    def change(self):
        self.page.locator('#add-text').click()

    def submit(self):
        self.save.click()

    def expect_error(self):
        expect(self.status).to_have_attribute('data-state', 'error')
        expect(self.save).to_be_enabled()

    def expect_saved(self):
        expect(self.status).to_have_text('Сохранено')
