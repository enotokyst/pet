"""Run isolated tests, then build a real Allure HTML report even after failures."""
import argparse
from datetime import datetime
import io
import json
from pathlib import Path
import subprocess
import sys
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '2.29.0'


def allure_command():
    # Закреплённая версия CLI; Python-адаптер устанавливается requirements/ui.txt.
    folder = ROOT / '.tools' / f'allure-{VERSION}'
    script = folder / 'bin' / ('allure.bat' if sys.platform == 'win32' else 'allure')
    if not script.exists():
        url = f'https://repo.maven.apache.org/maven2/io/qameta/allure/allure-commandline/{VERSION}/allure-commandline-{VERSION}.zip'
        print('Installing pinned Allure CLI', VERSION, flush=True)
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        target = (ROOT / '.tools').resolve()
        target.mkdir(exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            # Не извлекаем архив за пределы каталога инструментов.
            for name in archive.namelist():
                if not (target / name).resolve().is_relative_to(target):
                    raise ValueError('Unsafe archive member')
            archive.extractall(target)
    if not script.is_file():
        raise RuntimeError('Allure CLI archive layout is unexpected')
    if sys.platform != 'win32':
        script.chmod(0o755)
    return str(script)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--headed', action='store_true')
    parser.add_argument('--channel', default='chrome')
    parser.add_argument('--install-only', action='store_true')
    args = parser.parse_args()
    cli = allure_command()
    if args.install_only:
        return subprocess.call([cli, '--version'], cwd=ROOT)
    # Новый каталог для каждого прогона: старые результаты не смешиваются с новыми.
    run = ROOT / 'artifacts' / 'ui' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    run.mkdir(parents=True)
    command = [sys.executable, '-m', 'pytest', 'tests/ui', 'tests/system/test_http_tampering.py',
               '--browser-channel',args.channel,'--alluredir',str(run/'results'),
               '--junitxml',str(run/'junit.xml'),'-q','--tb=short']
    if args.headed:
        command.append('--headed')
    tests_code = subprocess.call(command, cwd=ROOT)
    # CLI генерирует настоящий автономный HTML, не только JSON-результаты.
    report_code = subprocess.call([cli,'generate',str(run/'results'),'-o',str(run/'report'),'--single-file'],cwd=ROOT)
    (run/'status.json').write_text(json.dumps({'pytest_exit':tests_code,'allure_exit':report_code},indent=2),encoding='utf-8')
    print('Report:',run/'report'/'index.html',flush=True)
    # Не превращаем упавшие тесты в зелёный запуск успешной генерацией отчёта.
    return tests_code or report_code


if __name__ == '__main__':
    raise SystemExit(main())
