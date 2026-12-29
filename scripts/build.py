"""Build the portable release from the same pinned inputs on any OS. Python >=3.9."""
import argparse
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
if __package__:
    from . import launcher
else:
    import launcher
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
META = {}
for stmt in ast.parse((ROOT / 'plugin/onlinepbx.py').read_text('utf-8')).body:
    if isinstance(stmt, ast.Assign) and isinstance(stmt.targets[0], ast.Name):
        if stmt.targets[0].id == 'VERSION':
            META[stmt.targets[0].id] = ast.literal_eval(stmt.value)

VERSION = META['VERSION']
if not re.fullmatch(r'\d+\.\d+\.\d+', VERSION):
    raise ValueError('Expected MAJOR.MINOR.PATCH')
SOURCE = 'https://github.com/astral-sh/python-build-standalone/releases/download/20261215/'
TARGETS = {
    'mac': ('macOS-arm64', 'aarch64-apple-darwin',
            '608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255'),
    'win': ('Windows-x64', 'x86_64-pc-windows-msvc',
            '51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da'),
}
RELEASE_TARGETS = ('win',)
WHEELS = json.loads((ROOT / 'scripts/wheels.json').read_text('utf-8'))


def sha(path):
    result = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def download(cache, filename, url, expected):
    path = cache / filename
    if path.is_file() and sha(path) == expected:
        return path
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix('.partial')
    print('Fetching', filename, flush=True)
    subprocess.run(['curl', '--disable', '--proto', '=https', '--proto-redir', '=https',
                    '--fail', '--location', '--silent', '--show-error', '--retry', '4', '--retry-all-errors',
                    '--connect-timeout', '30', '--max-time', '1200', '--output', str(tmp), url],
                   check=True)
    if sha(tmp) != expected:
        raise ValueError('SHA-256 mismatch for ' + filename)
    tmp.replace(path)
    return path


def unpack_runtime(source, dest):
    with tarfile.open(source, 'r:gz') as tar:
        for member in tar:
            if not member.isfile():
                continue
            parts = PurePosixPath(member.name).parts
            if not parts or parts[0] != 'python' or '..' in parts:
                raise ValueError('Unexpected runtime entry')
            if any(x.lower() in {'site-packages','include','scripts','libs','share',
                                 'pkgconfig','__pycache__'} for x in parts[1:3]):
                continue
            if 'site-packages' in parts or (parts[1] == 'bin' and parts[-1] != 'python3.12'):
                continue
            path = dest.joinpath(*parts)
            path.parent.mkdir(exist_ok=True, parents=True)
            with tar.extractfile(member) as f, path.open('wb') as out:
                shutil.copyfileobj(f, out)
            if member.mode & 0o111:
                path.chmod(0o755)


def unpack_wheel(file, dest):
    # All locked wheels are pure Python or CPython 3.12 binaries. Remap platlib DLLs.
    with zipfile.ZipFile(file) as whl:
        for member in whl.infolist():
            if member.is_dir():
                continue
            path = PurePosixPath(member.filename)
            if path.is_absolute() or '..' in path.parts or '\\' in member.filename:
                raise ValueError('Unsafe wheel path')
            parts = path.parts
            if parts[0].endswith('.data'):
                if parts[1] not in ('platlib', 'purelib'):
                    raise ValueError('Unhandled wheel layout')
                parts = parts[2:]
            target = dest.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with whl.open(member) as src, target.open('xb') as out:
                shutil.copyfileobj(src, out)


def package(target, cache, dest):
    name, arch, digest = TARGETS[target]
    prefix = 'onlinePBX-' + name
    stage = dest / prefix
    stage.mkdir()
    runtime = SOURCE + 'cpython-3.12.16%2B20261215-' + arch + '-install_only_stripped.tar.gz'
    unpack_runtime(download(cache, target + '.tar.gz', runtime, digest), stage)
    wheels = []
    for item in WHEELS:
        filename = item['file']
        if target not in item['targets']:
            continue
        source = download(cache / 'wheels', filename, item['url'], item['sha256'])
        unpack_wheel(source, stage / 'deps')
        wheels.append(filename)
    if len(wheels) != (33 if target == 'mac' else 35):
        raise ValueError('Check wheel lock')
    for file in ('onlinepbx.py', 'pbx_network.py', 'whisper_files.py', 'installer.py', 'installer_core.py', 'SKILL.md', 'prompt.txt'):
        shutil.copyfile(ROOT / 'plugin' / file, stage / file)
    for action in ('Setup', 'Compare'):
        filename = action + ('.command' if target == 'mac' else '.cmd')
        content = (ROOT / 'launchers' / filename).read_bytes().replace(b'\r\n', b'\n')
        (stage / filename).write_bytes(content if target == 'mac' else content.replace(b'\n', b'\r\n'))
        (stage / filename).chmod(0o755)
    shutil.copyfile(ROOT / 'docs/SETUP.md', stage / 'README.md')
    shutil.copytree(ROOT / 'licenses', stage / 'licenses')
    (stage / 'licenses/NOTICE.txt').write_text('\n'.join([runtime, 'Models and hashes: whisper_files.py', *wheels])+'\n', encoding='utf-8')
    (stage / 'licenses/LICENSE-Silero.txt').write_text('MIT License\n\nCopyright (c) 2020-present Silero Team\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software and associated documentation files (the "Software"), to deal\nin the Software without restriction, including without limitation the rights\nto use, copy, modify, merge, publish, distribute, sublicense, and/or sell\ncopies of the Software, and to permit persons to whom the Software is\nfurnished to do so, subject to the following conditions:\n\nThe above copyright notice and this permission notice shall be included in all\ncopies or substantial portions of the Software.\n\nTHE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR\nIMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,\nFITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE\nAUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER\nLIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,\nOUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE\nSOFTWARE.', encoding='utf-8')
    launcher.create(target, stage, VERSION)
    return stage


def build(args):
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage = package(args.target, args.cache.resolve(), Path(tmp))
        archive = out / (stage.name + '-' + VERSION + '.zip')
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=2) as z:
            for f in sorted(stage.rglob('*')):
                if f.is_file() and not f.is_symlink() and '__pycache__' not in f.parts:
                    kind = zipfile.ZIP_STORED if f.suffix == '.bin' else zipfile.ZIP_DEFLATED
                    z.write(f, f.relative_to(stage.parent).as_posix(), compress_type=kind)
        with zipfile.ZipFile(archive) as z:
            if z.testzip():
                raise ValueError('Damaged ZIP')
            if args.smoke:
                check = Path(tmp) / 'smoke'
                z.extractall(check)
                root = check / stage.name
                python = root / ('python/bin/python3.12' if args.target == 'mac' else 'python/python.exe')
                python.chmod(0o755)
                if args.target=='mac':
                    (root/'Setup.app/Contents/MacOS/Setup').chmod(0o755)
                subprocess.run([str(python), '-I', '-B', '-X', 'utf8', str(ROOT / 'tests/smoke.py'),
                                str(root), str(args.cache.resolve())], check=True, cwd=root, timeout=900,
                               env={**os.environ, 'HOME':str(check), 'LOCALAPPDATA':str(check)})
        archive.with_suffix('.zip.sha256').write_bytes((sha(archive)+'  '+archive.name+'\n').encode())
        print('Verified:', archive.name, archive.stat().st_size)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('target', choices=TARGETS)
    parser.add_argument('--cache', type=Path, default=ROOT / '.cache')
    parser.add_argument('--out', type=Path, default=ROOT / 'dist')
    parser.add_argument('--smoke', action='store_true', help='Run on matching OS and CPU only')
    parser.add_argument('--tag')
    args = parser.parse_args()
    if args.tag is not None and args.tag != 'v' + VERSION:
        parser.error('Tag must be v' + VERSION)
    build(args)
