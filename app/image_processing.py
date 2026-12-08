"""Local background segmentation; originals are kept for reversible editing."""
from pathlib import Path
from threading import Lock

from PIL import Image, ImageChops, ImageOps

_session = None
_lock = Lock()


def remove_image_background(source, target):
    global _session
    try:
        from rembg import new_session, remove
        with _lock:
            if _session is None:
                _session = new_session('u2netp', providers=['CPUExecutionProvider'])
            with Image.open(source) as original:
                image = ImageOps.exif_transpose(original).convert('RGBA')
                if image.width * image.height > 32_000_000:
                    raise ValueError('Размер изображения не должен превышать 32 млн пикселей.')
                result = remove(image, session=_session).convert('RGBA')
                result.putalpha(ImageChops.multiply(result.getchannel('A'), image.getchannel('A')))
                Path(target).parent.mkdir(parents=True, exist_ok=True)
                result.save(target, 'PNG')
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('Не удалось удалить фон. Проверьте установку rembg и доступность модели u2netp; исходное изображение сохранено.') from exc
    return str(target)
