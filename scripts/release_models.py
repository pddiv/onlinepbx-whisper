"""One-time public mirror of pinned speech models, with no call data."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from build import ROOT, download, sha

sys.path.insert(0, str(ROOT / 'plugin'))
from whisper_files import DEFAULT, TAG, MODELS, SOURCES, parts

HF = 'https://huggingface.co/'


def gh(*args):
    return subprocess.check_output(['gh', 'release', *args], text=True)


def prepare(cache):
    assets = []
    for name, files in MODELS.items():
        for filename, size, digest in files:
            source = download(cache / name, filename, HF + SOURCES[name] + filename + '?download=true', digest)
            with source.open('rb') as src:
                for part, length in parts(name, filename, size):
                    output = cache / part
                    with output.open('wb') as out:
                        while length:
                            chunk = src.read(min(length, 1024**2))
                            if not chunk:
                                raise ValueError('Incomplete model')
                            out.write(chunk)
                            length -= len(chunk)
                    assets.append(output)
    assets.append(download(cache, 'LICENSE-GigaAM.txt', HF + SOURCES[DEFAULT] + 'LICENSE.txt',
                           'd02ed0afc408cb4ed5eb34b233096ad8c3db8b6751cd9385276a6725dbf92925'))
    assets.append(ROOT / 'licenses/LICENSE-Whisper.txt')
    manifest = cache / 'SHA256SUMS.txt'
    manifest.write_bytes(''.join(f'{sha(path)}  {path.name}\n' for path in assets).encode())
    return assets + [manifest]


def publish():
    if os.environ.get('GH_REPO') != 'pddiv/onlinepbx-whisper':
        raise RuntimeError('Unexpected destination for the shared model release')
    expected = {part: length for name, files in MODELS.items() for file, size, _ in files
                for part, length in parts(name, file, size)}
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
        assets = prepare(Path(tmp))
        if not existing:
            gh('create', TAG, '--draft', '--target', os.environ['GITHUB_SHA'],
               '--title', 'onlinePBX · GigaAM Multilingual v2 и Faster-whisper Large V3',
               '--notes', 'Setup загрузит выбранную модель автоматически. Источники — ' +
               ', '.join('[' + name + '](' + HF + url.replace('/resolve/', '/tree/') + ')'
                         for name, url in SOURCES.items()) + '. Обе модели распространяются по MIT.')
        gh('upload', TAG, *assets, '--clobber')
        info = json.loads(gh('view', TAG, '--json', 'assets'))
        uploaded = {a['name']:a['size'] for a in info['assets'] if a['state']=='uploaded'}
        if not all(uploaded.get(f.name)==f.stat().st_size for f in assets):
            raise RuntimeError('Model upload incomplete')
        gh('edit', TAG, '--draft=false', '--latest=false')


if __name__ == '__main__':
    publish()
