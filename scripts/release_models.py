"""Bootstrap the shared public model release once from pinned upstream files."""
import json
import os
import subprocess
import sys
import tempfile
import shutil
import zipfile
from pathlib import Path

from build import ROOT, MODEL, download

sys.path.insert(0, str(ROOT / 'plugin'))
from whisper_files import TAG, MODELS


def gh(*args):
    return subprocess.check_output(['gh', 'release', *args], text=True)


def publish():
    if os.environ.get('GH_REPO') != 'pddiv/onlinepbx-whisper':
        raise RuntimeError('Unexpected destination for the shared model release')
    expected = {name: size for name, size, _ in MODELS.values()}
    manifest = 'SHA256SUMS.txt'
    license_file = ROOT / 'licenses' / 'LICENSE-Whisper.txt'
    expected[license_file.name] = license_file.stat().st_size
    sums = ''.join(f'{digest}  {name}\n' for name, _, digest in MODELS.values()).encode()
    expected[manifest] = len(sums)
    try:
        existing = json.loads(gh('view', TAG, '--json', 'isDraft,assets'))
    except subprocess.CalledProcessError:
        existing = None
    if existing and not existing['isDraft']:
        sizes = {a['name']: a['size'] for a in existing['assets']}
        if not expected.items() <= sizes.items():
            raise RuntimeError('Incomplete published model release. Refusing to overwrite.')
        return
    with tempfile.TemporaryDirectory() as tmp:
        cache = Path(tmp)
        # Reuse the already published v1.0.0 payload, verifying each model
        # independently. The pinned source also works without the old release.
        archive = 'onlinePBX-Windows-x64-1.0.0.zip'
        try:
            gh('download', 'v1.0.0', '--pattern', archive, '--dir', cache)
            with zipfile.ZipFile(cache / archive) as old:
                for filename, size, digest in MODELS.values():
                    item = old.getinfo('onlinePBX-Windows-x64/models/' + filename)
                    if item.file_size == size:
                        with old.open(item) as src, (cache / filename).open('wb') as dest:
                            shutil.copyfileobj(src, dest)
        except (subprocess.CalledProcessError, zipfile.BadZipFile, KeyError):
            pass
        assets = [download(cache, filename, MODEL + filename, digest)
                  for filename, _, digest in MODELS.values()]
        (cache / manifest).write_bytes(sums)
        if not existing:
            gh('create', TAG, '--draft', '--target', os.environ['GITHUB_SHA'],
               '--title', 'Whisper · Small и Large V3 Turbo · Q5',
               '--notes', 'Модели для onlinePBX. Установщик сам загружает выбранную модель. '
               'OpenAI Whisper (MIT), конвертация whisper.cpp. '
               '[Источник](https://huggingface.co/ggerganov/whisper.cpp/tree/' +
               MODEL.rstrip('/').split('/')[-1] + ').')
        gh('upload', TAG, *assets, cache / manifest, license_file, '--clobber')
        info = json.loads(gh('view', TAG, '--json','assets'))
        if not expected.items() <= {a['name']:a['size'] for a in info['assets']}.items():
            raise RuntimeError('Model upload incomplete')
        gh('edit', TAG, '--draft=false', '--latest=false')


if __name__ == '__main__':
    publish()
