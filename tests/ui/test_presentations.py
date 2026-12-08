from playwright.sync_api import expect
from .pages import PresentationPage


def test_create(logged_ui):
    editor = PresentationPage(logged_ui)
    editor.create('UI creation', 'UI source text')
    expect(logged_ui.get_by_label('Название проекта',exact=True)).to_have_value('UI creation')


def test_edit(logged_ui):
    editor = PresentationPage(logged_ui)
    editor.create('UI edit', 'Original content')
    editor.edit_text('Changed content persisted')


def test_preview(logged_ui):
    editor = PresentationPage(logged_ui)
    editor.create('UI preview', 'Unique preview content')
    editor.preview()
    expect(logged_ui.locator('[data-slide-id]').first).to_contain_text('Unique preview content')
