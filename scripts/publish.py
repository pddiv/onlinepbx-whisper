"""Publish a clean, tagged checkout to a new private or previously bound repository on github.com."""
import base64
import getpass
import json
import os
import re
import subprocess
import sys
import time
import warnings
from pathlib import Path
from urllib import request, error

ROOT = Path(__file__).resolve().parents[1]
NAME = 'onlinepbx-whisper'
BINDING = ROOT / '.git' / 'onlinepbx-publish.json'
GIT = '/usr/bin/git'
BASE = 'https://api.github.com'
class Stop(Exception):
    pass


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class GitHub:
    def __init__(self, token):
        self.token = token
        self.http = request.build_opener(NoRedirect())

    def api(self, path, body=None, optional=False):
        req = request.Request(BASE + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'Accept':'application/vnd.github+json','User-Agent':'onlinePBX-local-publisher',
                     'Content-Type':'application/json','Authorization':'Bearer ' + self.token})
        try:
            with self.http.open(req,timeout=25) as resp:
                if path == '/user':
                    scopes = resp.headers.get('X-OAuth-Scopes','')
                    if scopes and not {'repo','workflow'} <= set(scopes.replace(' ','').split(',')):
                        raise Stop('Для classic PAT нужны права repo и workflow.')
                return json.load(resp)
        except error.HTTPError as err:
            if err.code == 404 and optional:
                return None
            reason = {401:'Проверьте срок действия токена.',403:'Проверьте разрешения токена и лимиты GitHub.',
                      404:'Нет доступа к ресурсу. Проверьте доступ к новому приватному репозиторию.',
                      422:'Имя занято или запрос отклонён. Существующий репозиторий не изменён.'}
            raise Stop('GitHub HTTP %s. %s' % (err.code,reason.get(err.code,'Повторите запуск позже.'))) from None
        except (OSError, ValueError):
            raise Stop('Не удалось связаться с api.github.com. Проверьте сеть и TLS.') from None


def git(*args, token=None):
    # No inherited Git configuration, traces or credential helpers. No token in argv or remote.
    env = {k:os.environ[k] for k in ('HOME','TMPDIR') if k in os.environ}
    env.update(PATH='/usr/bin:/bin:/usr/sbin:/sbin',LC_ALL='C',GIT_CONFIG_NOSYSTEM='1',
               GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT='0')
    if token:
        auth = base64.b64encode(('x-access-token:'+token).encode()).decode('ascii')
        env.update(GIT_CONFIG_COUNT='1',GIT_CONFIG_KEY_0='http.https://github.com/.extraHeader',
                   GIT_CONFIG_VALUE_0='Authorization: Basic '+auth)
    result = subprocess.run([GIT,'-c','credential.helper=','-c','http.followRedirects=false',*args],
                            cwd=ROOT, env=env, capture_output=True, text=True,timeout=120)
    if result.returncode:
        if args[0]=='push':
            raise Stop('GitHub не принял git push. Проверьте сеть, права Contents и Workflows, а также правила веток и тегов. Повторный запуск безопасен.')
        raise Stop('Ошибка Git при выполнении '+args[0]+'. Проверьте репозиторий, ветку и тег версии.')
    return result.stdout.strip()


def preflight():
    if not (ROOT/'.git').is_dir() or git('branch','--show-current') != 'main':
        raise Stop('Нужен локальный Git-репозиторий на ветке main.')
    if git('status','--porcelain'):
        raise Stop('Есть незакоммиченные файлы. Проверьте их и зафиксируйте нужные изменения до публикации.')
    text = (ROOT/'plugin/onlinepbx.py').read_text('utf-8')
    match = re.search(r"^VERSION\s*=\s*['\"](\d+\.\d+\.\d+)['\"]",text,re.M)
    if not match:
        raise Stop('Проверьте VERSION в plugin/onlinepbx.py.')
    tag = 'v'+match.group(1)
    sha = git('rev-parse','HEAD')
    if git('rev-parse','--verify','refs/tags/'+tag+'^{commit}') != sha:
        raise Stop('Тег '+tag+' должен указывать на текущий коммит.')
    return tag,sha


def ensure_repo(gh, login):
    full = login+'/'+NAME
    bound = BINDING.exists()
    if bound:
        saved = json.loads(BINDING.read_text(encoding='utf-8'))
        if saved['full_name'] != full:
            raise Stop('Ранее выбран другой аккаунт. Ничего не изменено.')
        info = gh.api('/repos/'+full)
        if saved['id'] != info['id']:
            raise Stop('ID репозитория изменился. Ничего не отправлено.')
    else:
        if gh.api('/repos/'+full,optional=True) is not None:
            raise Stop('Репозиторий '+full+' уже существует. Не буду записывать в него код.')
        info = gh.api('/user/repos', {'name':NAME, 'private':True,'auto_init':False,
                                      'description':'Local Whisper transcription of onlinePBX calls for ChatGPT Desktop'})
        if info['private'] is True and info['full_name']==full:
            with BINDING.open('x',encoding='utf-8') as f:
                json.dump({'id':info['id'],'full_name':full},f)
    if (bound and info.get('private') is False and info.get('full_name')=='pddiv/onlinepbx-whisper'
        and full==info['full_name'] and info.get('id')==1516732184 and not info.get('archived')
        and info.get('permissions',{}).get('push')):
        print('Публикация в открытый репозиторий https://github.com/'+full,flush=True)
        return full
    if info['private'] is not True or info['full_name']!=full:
        raise Stop('Ожидался приватный репозиторий в личном аккаунте. Загрузка остановлена.')
    return full


def check_release(gh,full,tag,sha):
    url = 'https://github.com/'+full
    print('Сборка:',url+'/actions')
    print('Страница версии:',url+'/releases/tag/'+tag)
    platforms=['macOS-arm64','Windows-x64']
    if tag=='v1.3.0':platforms=['Windows-x64']
    expected = {'onlinePBX-'+platform+'-'+tag[1:]+suffix
                for platform in platforms for suffix in ['.zip','.zip.sha256']}
    path = '/repos/'+full
    previous=''
    for _ in range(90):
        release=gh.api(path+'/releases/tags/'+tag,optional=True)
        if release and not release['draft']:
            available={a['name'] for a in release['assets'] if a['state']=='uploaded' and a['size']>0}
            if expected <= available:
                print('Готово. Файлы выпуска и контрольные суммы опубликованы.')
                print(url+'/releases/latest')
                return
            raise Stop('Неполный набор файлов релиза. Проверьте страницу версии.')
        try:
            records=gh.api(path+'/actions/workflows/release.yml/runs?head_sha='+sha+'&per_page=50',optional=True)
        except Stop:
            records=None
        runs=[r for r in (records or {}).get('workflow_runs',[]) if r.get('head_branch')==tag]
        if runs:
            run=runs[0]
            if run['status']!=previous:
                print('GitHub Actions:', run['status'],run['html_url'],flush=True)
                previous=run['status']
            if previous=='completed' and run.get('conclusion')!='success':
                raise Stop('Сборка остановилась. Проверьте Actions и перезапустите неуспешные задания.')
        time.sleep(10)
    raise Stop('Код и тег отправлены. За 15 минут релиз не подтвердился. Проверьте Actions.')


def main():
    if not sys.stdin.isatty():
        raise Stop('Запустите файл в локальном Терминале.')
    tag, sha = preflight()
    print('Репозиторий GitHub · '+NAME+' · '+tag)
    token=os.environ.pop('GITHUB_TOKEN','')
    if not token:
        with warnings.catch_warnings():
            warnings.simplefilter('error',getpass.GetPassWarning)
            token=getpass.getpass('Токен GitHub (ввод скрыт): ').strip()
    if not re.fullmatch('[A-Za-z0-9_]{15,512}',token):
        raise Stop('Некорректный формат или пустой ввод. Отменено.')
    gh = GitHub(token)
    login = gh.api('/user')['login']
    if not re.fullmatch('[A-Za-z0-9-]+',login):
        raise Stop('Неожиданный ответ GitHub.')
    remote = 'https://github.com/'+login+'/'+NAME+'.git'
    has_origin = 'origin' in git('remote').splitlines()
    if has_origin and (git('remote','get-url','--push','--all','origin')!=remote or git('remote','get-url','origin')!=remote):
        raise Stop('Уже настроен другой origin. Ничего не изменено.')
    print('Аккаунт GitHub:', login, '· ветка main · коммит',sha[:10])
    if BINDING.exists():
        print('Цель:', remote, '· для открытого репозитория код и сборки будут видны всем.')
    if input('Enter — продолжить, любой текст — отменить: ').strip():
        raise Stop('Отменено.')
    full=ensure_repo(gh,login)
    print('Репозиторий: https://github.com/'+full,flush=True)
    if not has_origin:
        git('remote','add','origin',remote)
    if git('remote','get-url','--push','--all','origin')!=remote or preflight()!=(tag,sha):
        raise Stop('Настройки или версия изменились. Отменено.')
    git('push','--set-upstream','origin','refs/heads/main:refs/heads/main',token=token)
    git('push','origin','refs/tags/'+tag+':refs/tags/'+tag,token=token)
    print('Код и тег загружены. Ожидание релиза не мешает работе GitHub Actions.',flush=True)
    check_release(gh,full,tag,sha)


if __name__=='__main__':
    try:
        main()
    except Stop as exc:
        print(str(exc),file=sys.stderr)
        sys.exit(1)
    except (EOFError,KeyboardInterrupt):
        print('Проверка прервана. Уже запущенная сборка в GitHub продолжится.')
        sys.exit(1)
    except Exception as exc:
        print('Не удалось завершить публикацию ('+type(exc).__name__+'). Данные авторизации скрыты.',file=sys.stderr)
        sys.exit(1)
