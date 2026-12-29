"""Verified per-user model cache. Download only from the public model release."""
import hashlib
import http.client
import os
import ssl
import sys
import tempfile
from pathlib import Path
from urllib import parse, request

TAG = 'whisper-q5-v1'
RELEASE = 'https://github.com/pddiv/onlinepbx-whisper/releases/download/' + TAG + '/'
MODELS = {
    'small': ('ggml-small-q5_1.bin', 190085487, 'ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb'),
    'turbo': ('ggml-large-v3-turbo-q5_0.bin', 574041195, '394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2'),
}


class ModelError(Exception):
    pass


def valid(path, size, digest):
    try:
        if path.stat().st_size != size:
            return False
        with path.open('rb') as src:
            checksum = hashlib.sha256()
            for block in iter(lambda: src.read(1024 * 1024), b''):
                checksum.update(block)
        return checksum.hexdigest() == digest
    except OSError:
        return False


class GitHubRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = parse.urlsplit(newurl)
        if url.scheme != 'https' or url.netloc not in (
                'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'):
            raise ModelError('GitHub перенаправил загрузку на неизвестный сервер.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_release(filename):
    import certifi
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    opener = request.build_opener(GitHubRedirect(), request.HTTPSHandler(context=context))
    return opener.open(RELEASE + filename, timeout=60)


def ensure(name, cache, legacy, *, progress=False):
    filename, size, digest = MODELS[name]
    target = cache / filename
    if valid(target, size, digest):
        return target
    old = legacy / filename
    tmp = None
    try:
        cache.mkdir(parents=True, exist_ok=True)
        local = valid(old, size, digest)
        if progress:
            print(('Переносим из старой установки' if local else 'Скачиваем из GitHub') +
                  f' Whisper {name} · {size / 1e6:.0f} МБ', flush=True, file=sys.stderr)
        with tempfile.NamedTemporaryFile(dir=cache, prefix=filename+'.', suffix='.part', delete=False) as out:
            tmp = Path(out.name)
            with (old.open('rb') if local else open_release(filename)) as src:
                count = 0
                sha = hashlib.sha256()
                mark = 10
                while True:
                    chunk = src.read(min(1024 * 1024, size + 1 - count))
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > size:
                        raise ModelError('Файл модели больше ожидаемого.')
                    sha.update(chunk)
                    out.write(chunk)
                    if progress and count * 100 >= mark * size:
                        print(f'{mark}%', end=' ' if mark < 100 else '\n', flush=True, file=sys.stderr)
                        mark += 10
            if count != size or sha.hexdigest() != digest:
                raise ModelError('Не совпадает размер или SHA-256 модели. Повторите Setup.')
        os.replace(tmp, target)
        return target
    except (OSError, ValueError, http.client.HTTPException):
        raise ModelError('Не удалось сохранить модель. Проверьте место на диске и доступ к GitHub. '
                         f'Можно вручную сохранить {RELEASE + filename} в {cache} и повторить Setup.') from None
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)
