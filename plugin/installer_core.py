"""User-local installation and explicit updates from the public GitHub release."""
import contextlib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from urllib import request
import uuid
import zipfile

import onlinepbx as pbx

ROOT, DATA = pbx.ROOT, pbx.DATA
MARKER = DATA / 'installation.json'
REPO = 'pddiv/onlinepbx-whisper'
WIN = os.name == 'nt'
PLATFORM = 'Windows-x64' if WIN else 'macOS-arm64'
PYTHON = 'python/python.exe' if WIN else 'python/bin/python3.12'
GUI = 'python/pythonw.exe' if WIN else PYTHON
LAUNCHER = 'Setup.exe' if WIN else 'Setup.app/Contents/MacOS/Setup'
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
Problem = pbx.Problem


def version(value):
    if not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,6}){2}', value):
        raise Problem('Не удалось проверить номер версии.')
    return tuple(map(int, value.split('.')))


def installed(folder):
    # Read a version from the old folder without executing the old installation.
    try:
        if not all((folder / f).is_file() for f in (PYTHON, 'SKILL.md', 'prompt.txt', 'onlinepbx.py')):
            return None
        with (folder / 'onlinepbx.py').open(encoding='utf-8') as source:
            code = source.read(65536)
        match = re.search(r"""^VERSION\s*=\s*['"]([0-9.]+)['"]""", code, re.M)
        if match and 'OnlinePBXLocal' in code and 'onlinepbx-local-v1' in code:
            version(match[1])
            return match[1]
    except (OSError, UnicodeError, Problem):
        pass
    return None


def destination():
    try:
        path = Path(json.loads(MARKER.read_text('utf-8'))['root'])
        if path.is_absolute() and installed(path):
            return path.resolve()
    except (OSError, ValueError, TypeError, KeyError):
        pass
    if (ROOT / 'marketplace/plugins/onlinepbx/.mcp.json').is_file():
        return ROOT
    return DATA / 'program'


def command(folder, *args, gui=False):
    return [str(folder / (GUI if gui else PYTHON)), '-I', '-B', '-X', 'utf8',
            str(folder / ('installer.py' if gui else 'onlinepbx.py')), *args]


def run(folder, *args, timeout=60):
    result = subprocess.run(command(folder, *args), cwd=folder, timeout=timeout,
                            stdin=subprocess.DEVNULL, capture_output=True, creationflags=FLAGS)
    if result.returncode:
        raise Problem('Не удалось запустить установленный плагин. Проверьте права и доступность папки.')
    return result.stdout.decode('utf-8')


def launch(folder, *args):
    return subprocess.Popen(command(folder, *args, gui=True), cwd=folder, creationflags=FLAGS,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def metadata(data, current):
    tag = data['tag_name']
    if data.get('draft') or data.get('prerelease') or not tag.startswith('v'):
        raise Problem('GitHub не вернул стабильный выпуск.')
    if version(tag[1:]) <= version(current):
        return None
    name = f'onlinePBX-{PLATFORM}-{tag[1:]}.zip'
    url = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
    for asset in data['assets']:
        if asset['name'] == name and asset['browser_download_url'] == url:
            digest = asset.get('digest') or ''
            if (re.fullmatch('sha256:[0-9a-f]{64}', digest) and asset.get('state') == 'uploaded'
                    and 0 < asset['size'] <= 512 * 1024**2):
                return tag[1:], url, digest[7:], asset['size']
    raise Problem('Для вашей платформы нет готового архива с контрольной суммой.')


def remote(url):
    opener = request.build_opener(pbx.whisper_files.GitHubRedirect(),
                                  request.HTTPSHandler(context=pbx.network.tls()))
    return opener.open(request.Request(url, headers={'User-Agent':'onlinePBX-Setup/'+pbx.VERSION}),timeout=45)


def latest(current):
    try:
        with remote(f'https://api.github.com/repos/{REPO}/releases/latest') as response:
            return metadata(json.loads(response.read(1024**2)), current)
    except (OSError, KeyError, TypeError, AttributeError, ValueError, pbx.whisper_files.ModelError):
        raise Problem('Не удалось проверить обновления. Проверьте доступ к GitHub и повторите попытку.') from None


def extract(archive, parent, expected):
    prefix = 'onlinePBX-' + PLATFORM
    budget = 1536 * 1024**2
    with zipfile.ZipFile(archive) as z:
        for item in z.infolist():
            path = PurePosixPath(item.filename)
            budget -= item.file_size
            if (budget < 0 or not path.parts or path.parts[0] != prefix or '..' in path.parts
                    or ':' in item.filename or chr(92) in item.filename or stat.S_ISLNK(item.external_attr >> 16)
                    or any(s.endswith((' ','.')) or os.path.isabs(s) for s in path.parts)):
                raise Problem('Неверная структура архива обновления.')
            if item.is_dir():
                continue
            output = parent.joinpath(*path.parts)
            output.parent.mkdir(parents=True,exist_ok=True)
            with z.open(item) as src, output.open('xb') as dst:
                shutil.copyfileobj(src, dst)
            if not WIN and item.external_attr >> 16 & 0o111:
                output.chmod(0o755)
    folder = parent / prefix
    if installed(folder) != expected or not all((folder / f).is_file() for f in ('installer.py', GUI, LAUNCHER)):
        raise Problem('Версия или состав обновления не совпали с ожидаемыми.')
    return folder


def download(info, progress):
    release,url,digest,size=info
    if version(release) <= version(pbx.VERSION):
        raise Problem('Установлена актуальная версия.')
    DATA.mkdir(exist_ok=True, parents=True)
    stage = Path(tempfile.mkdtemp(prefix='update-',dir=DATA))
    archive = stage / 'release.zip'
    try:
        sha = hashlib.sha256()
        with remote(url) as src, archive.open('xb') as out:
            count = 0
            while True:
                chunk = src.read(512*1024)
                if not chunk:
                    break
                count += len(chunk)
                if count>size:
                    raise Problem('Размер обновления не совпал.')
                sha.update(chunk)
                out.write(chunk)
                progress('Скачиваем обновление', count/size*90)
        if count != size or sha.hexdigest() != digest:
            raise Problem('Проверка SHA-256 не пройдена. Установленная версия не изменена.')
        progress('Распаковываем проверенный архив', 93)
        folder = extract(archive,stage,release)
        archive.unlink()
        return folder
    except Exception:
        shutil.rmtree(stage,ignore_errors=True)
        raise


def validate_target(target):
    if not target.is_absolute() or target.is_symlink() or target == DATA or target in DATA.parents:
        raise Problem('Выберите отдельную папку плагина.')
    if target != ROOT and (target in ROOT.parents or ROOT in target.parents):
        raise Problem('Папка установки должна находиться отдельно от распакованного архива.')
    old = installed(target)
    if target.exists() and not old and (not target.is_dir() or any(target.iterdir())):
        raise Problem('Выберите пустую папку или папку прежнего плагина с файлом onlinepbx.py.')
    if old and version(old)>version(pbx.VERSION):
        raise Problem('В выбранной папке уже установлена более новая версия.')
    return old


def copy_package(source, dest):
    names = ('onlinepbx.py','pbx_network.py','whisper_files.py','installer.py','installer_core.py',
             'SKILL.md','prompt.txt','README.md','licenses','deps','python','Setup.exe','Setup.app',
             'Setup.command','Setup.cmd','Compare.command','Compare.cmd','icon.png')
    for name in names:
        path=source/name
        if path.is_dir():
            shutil.copytree(path,dest/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        elif path.is_file():
            shutil.copy2(path,dest/name)


def activate(target, progress, commit=lambda:None):
    old = validate_target(target)
    target.parent.mkdir(parents=True,exist_ok=True)
    if target == ROOT:
        run(target,'prepare')
        commit()
        return None
    backup=None
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.onlinepbx-') as tmp:
        new=Path(tmp)/'program'
        new.mkdir()
        progress('Копируем программу',82)
        copy_package(ROOT,new)
        if old:
            if (target/'prompt.txt').is_symlink():
                raise Problem('Сохраните prompt.txt обычным файлом и повторите установку.')
            shutil.copyfile(target/'prompt.txt',new/'prompt.txt')
        if installed(new)!=pbx.VERSION or not (new/LAUNCHER).is_file():
            raise Problem('Распакуйте архив целиком и запустите установку ещё раз.')
        progress('Проверяем запуск',91)
        run(new,'prepare')
        if target.exists():
            backup=target.with_name(target.name+'-backup-'+(old or 'empty')+'-'+uuid.uuid4().hex[:6])
            for i in range(6):
                try:
                    target.rename(backup)
                    break
                except PermissionError:
                    if i==5:
                        raise Problem('Закройте ChatGPT и окна прежней версии, затем повторите обновление.') from None
                    time.sleep(0.5)
        moved=False
        try:
            new.rename(target)
            moved=True
            run(target,'prepare')
            probe_tools(target)
            commit()
        except Exception:
            if moved:
                target.rename(new)
            if backup:
                backup.rename(target)
            raise
    return backup


def configure(target,domain,token,name,network,progress):
    validate_target(target)
    if domain:
        pbx.domain_name(domain)
        if token and (not token.isascii() or not token.isprintable() or len(token)>500):
            raise Problem('Проверьте формат API-ключа.')
        pbx.NETWORK=network
        progress('Проверяем подключение к АТС',4)
        if network!='system':
            try:pbx.network.probe(network)
            except pbx.network.NetworkError as exc:raise Problem(str(exc)) from None
        try:previous=pbx.domain()
        except Problem:previous=''
        if token or previous!=domain or network!=pbx.saved_network():
            pbx.PBX(domain).auth(token or pbx.secret(domain))
    elif token:
        raise Problem('Укажите домен АТС или очистите поле ключа.')
    progress('Проверяем модель на диске',8)
    try:
        pbx.whisper_files.ensure(name,pbx.CACHE,ROOT/'models',
            notify=lambda percent:progress('Скачиваем модель',8+percent*0.68))
    except pbx.whisper_files.ModelError as exc:
        raise Problem(str(exc)) from None
    def commit():
        config={'domain':domain,'model':name,'network':network}
        previous=pbx.CONFIG.read_bytes() if pbx.CONFIG.is_file() else None
        pbx.writejson(pbx.CONFIG,config)
        try:
            if token:
                pbx.vault().set_password(pbx.SERVICE,domain,token)
        except Exception:
            if previous is None:pbx.CONFIG.unlink(missing_ok=True)
            else:pbx.CONFIG.write_bytes(previous)
            raise Problem('Не удалось сохранить ключ в системном хранилище.') from None
    return install(target,progress,commit)


def install(target,progress,commit=lambda:None):
    DATA.mkdir(parents=True,exist_ok=True)
    lock=DATA/'installer.lock'
    # The OS releases this lock even if the application is interrupted.
    with lock.open('a+b') as guard:
        try:
            if WIN:
                import msvcrt
                guard.seek(0)
                msvcrt.locking(guard.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise Problem('Установка уже идёт в другом окне.') from None
        backup=activate(target,progress,commit)
        with contextlib.suppress(OSError):
            pbx.writejson(MARKER,{'root':str(target),'version':pbx.VERSION})
        progress('Установка завершена',100)
        return backup


def codex_path():
    candidates=[]
    if WIN:
        for base in ('LOCALAPPDATA','ProgramFiles'):
            path=Path(os.environ.get(base,''))
            if path.is_absolute():
                for name in ('Codex','ChatGPT','Programs/Codex','Programs/ChatGPT'):
                    candidates.append(path/name/'resources/codex.exe')
        # Microsoft Store installs the CLI inside the app, often outside PATH.
        try:
            ps=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
            query=("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
                   "Get-AppxPackage -Name 'OpenAI.Codex' | Select-Object -ExpandProperty InstallLocation")
            for line in subprocess.check_output([str(ps),'-NoProfile','-NonInteractive','-Command',query],
                    stderr=subprocess.DEVNULL,timeout=10,creationflags=FLAGS).decode('utf-8-sig').splitlines():
                if line.strip():
                    for folder in ('app/resources','resources'):
                        candidates.append(Path(line.strip())/folder/'codex.exe')
        except (OSError,KeyError,subprocess.SubprocessError,UnicodeError):pass
    else:
        for base in (Path('/Applications'),Path.home()/'Applications'):
            for app in ('ChatGPT.app','Codex.app'):
                resources=base/app/'Contents/Resources'
                candidates.extend([resources/'codex-cli/CodexCLI.app/Contents/MacOS/codex',resources/'codex'])
        candidates.extend([Path('/opt/homebrew/bin/codex'),Path('/usr/local/bin/codex')])
    exe=shutil.which('codex.exe' if WIN else 'codex')
    if exe:candidates.append(Path(exe))
    for p in candidates:
        if p.is_absolute() and p.is_file() and os.access(p,os.X_OK) and p.resolve().parent not in (ROOT,Path.cwd()):
            return str(p)
    return None


def cli(exe,*args):
    r=subprocess.run([exe,*args],stdin=subprocess.DEVNULL,capture_output=True,
                     timeout=45,creationflags=FLAGS,cwd=DATA if DATA.is_dir() else Path.home())
    if r.returncode:
        raise Problem('Codex отклонил команду. Проверьте доступ к настройкам и версию Codex.')
    return r.stdout.decode('utf-8-sig')


def entries(exe):
    rows=json.loads(cli(exe,'mcp','list','--json'))
    if not isinstance(rows,list):
        raise Problem('Не удалось прочитать список серверов Codex.')
    return [row for row in rows if row.get('name','').casefold()=='onlinepbx' or
            any(Path(a).name.casefold()=='onlinepbx.py' for a in row.get('transport',{}).get('args',[]) or [])]


def old_folder(rows):
    for row in rows:
        for arg in row.get('transport',{}).get('args',[]) or []:
            path=Path(arg)
            if path.is_absolute() and path.name.casefold()=='onlinepbx.py' and installed(path.parent):
                return path.parent.resolve()
    return None


def matches(row,target):
    tr=row.get('transport',{})
    return (row.get('enabled') is True and tr.get('type')=='stdio' and
            Path(tr.get('command') or '').resolve()==(target/PYTHON).resolve() and
            any(Path(a).is_absolute() and Path(a).resolve()==(target/'onlinepbx.py').resolve() for a in tr.get('args',[]))
            and not row.get('disabled_tools') and (row.get('enabled_tools') is None or
            set(pbx.methods)<=set(row['enabled_tools'])))


def probe_tools(target):
    packets=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-06-18'}},
             {'jsonrpc':'2.0','method':'notifications/initialized'},
             {'jsonrpc':'2.0','id':2,'method':'tools/list'}]
    r=subprocess.run(command(target,'serve'),input=b''.join(json.dumps(q).encode()+b'\n' for q in packets),
                     capture_output=True,timeout=30,cwd=target,creationflags=FLAGS)
    reply=[json.loads(line)['result'] for line in r.stdout.splitlines()]
    if (r.returncode or len(reply)!=2 or reply[0]['serverInfo']['version']!=installed(target)
            or {t['name'] for t in reply[1]['tools']}!=set(pbx.methods)):
        raise Problem('Плагин не вернул ожидаемый набор инструментов.')


def connect(target, direct=False, exe=None, check_only=False):
    probe_tools(target)
    exe=exe or codex_path()
    if not exe:
        raise Problem('Codex CLI не найден. Укажите путь к нему или скопируйте параметры подключения.')
    rows=entries(exe)
    if rows:
        if len(rows)==1 and matches(rows[0],target):
            return 'Codex видит сервер. Плагин вернул все три инструмента.'
        raise Problem('В Codex уже есть другое или отключённое подключение onlinePBX. Проверьте путь в настройках MCP. Изменения не внесены.')
    if check_only:
        raise Problem('Сервер запускается, но Codex пока не показывает его среди активных подключений.')
    if direct:
        cli(exe,'mcp','add','onlinepbx','--',*command(target,'serve'))
    else:
        cli(exe,'plugin','marketplace','add',str(target/'marketplace'))
        cli(exe,'plugin','add','onlinepbx@pbx-local')
    rows=entries(exe)
    if len(rows)!=1 or not matches(rows[0],target):
        raise Problem('Codex пока не подтвердил подключение. Перезапустите его и повторите проверку.')
    return 'Codex подключён. Доступны три инструмента onlinePBX.'


def start_menu(folder, programs=None):
    """Create a per-user shortcut to the permanent installer, without admin rights."""
    if not WIN:
        return
    ps=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    script="""
$ErrorActionPreference='Stop'
$menu = $env:PBX_MENU
if (-not $menu) { $menu=[Environment]::GetFolderPath('Programs') }
$path=Join-Path $menu 'onlinePBX.lnk'
$link=(New-Object -ComObject WScript.Shell).CreateShortcut($path)
if ((Test-Path -LiteralPath $path) -and $link.Description -ne 'onlinePBX Local Setup') { exit 2 }
$link.TargetPath=Join-Path $env:PBX_FOLDER 'Setup.exe'
$link.WorkingDirectory=$env:PBX_FOLDER
$link.Description='onlinePBX Local Setup'
$link.Save()
"""
    subprocess.run([str(ps),'-NoProfile','-NonInteractive','-Command',script],check=True,
                   env={**os.environ,'PBX_FOLDER':str(folder),'PBX_MENU':str(programs or '')},
                   timeout=20,creationflags=FLAGS,capture_output=True)
