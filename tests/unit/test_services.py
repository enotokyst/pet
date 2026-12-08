import pytest
import requests

from app.services import fetch_bing_image, structure_text


@pytest.mark.parametrize("sentence_count,max_slides", [(33, 8), (65, 8), (25, 4)])
def test_structure_text_preserves_all_source_sentences(sentence_count, max_slides):
    source = " ".join(f"Предложение {number}." for number in range(1, sentence_count + 1))

    slides = structure_text(source, max_slides=max_slides)

    assert 1 <= len(slides) <= max_slides
    assert " ".join(slide["text"] for slide in slides) == source


def test_bing_timeout_is_recoverable(monkeypatch, tmp_path):
    def timeout(*args, **kwargs):
        raise requests.Timeout("Search timed out")

    monkeypatch.setattr("app.services.requests.get", timeout)

    assert fetch_bing_image("Test illustration", tmp_path) is None
    assert not list(tmp_path.iterdir())


def test_bing_http_error_is_recoverable(monkeypatch, tmp_path):
    response = requests.Response()
    response.status_code = 503
    monkeypatch.setattr("app.services.requests.get", lambda *args, **kwargs: response)

    assert fetch_bing_image("Test illustration", tmp_path) is None
    assert not list(tmp_path.iterdir())
