"""Verified per-user model cache. Download only from the public model release."""
import hashlib
import http.client
import os
import ssl
import sys
import tempfile
from pathlib import Path
from urllib import parse, request

TAG = 'speech-int8-v1'
RELEASE = 'https://github.com/pddiv/onlinepbx-whisper/releases/download/' + TAG + '/'
DEFAULT = 'gigaam-multilingual-v2'
SOURCES = {
    DEFAULT: 'istupakov/gigaam-multilingual-v2-onnx/resolve/39b9977f675ece233cb98c6a6aad03262bc47165/',
    'large-v3': 'SYSTRAN/faster-whisper-large-v3/resolve/edaa852ec7e145841d8ffdb056a99866b5f0a478/',
}
MODELS = {
    'gigaam-multilingual-v2': (
        ('config.json', 747, '4fcfd475591690a69ac45701efe44d12f435f7db12fef2200a80d88dc0699bdb'),
        ('multilingual_v2_rnnt_e2e_decoder.int8.onnx', 5999257, '962c905310387da180527fc46c5ede8b603faf8877a30a7f5e1a60236dfdb52e'),
        ('multilingual_v2_rnnt_e2e_joint.int8.onnx', 1775018, '67cbbafbd22625012f25bce351add925f62cff7bfb7b73238676a5a57374cd92'),
        ('multilingual_v2_rnnt_e2e_vocab.txt', 40401, '0d6873073f5ba056dcd2ecd57654f27ff84c2474c7b399b6d39a9dfecdf533f1'),
        ('multilingual_v2_rnnt_encoder.int8.onnx', 796124069, 'dc27136594f12c6584ce9f71e24a09c915056586fb4fdcf124044fd237e3b5cf'),
    ),
    'large-v3': (
        ('config.json', 2394, 'a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9'),
        ('model.bin', 3087284237, '69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1'),
        ('preprocessor_config.json', 340, '7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711'),
        ('tokenizer.json', 2480617, '6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca'),
        ('vocabulary.json', 1068114, 'c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1'),
    ),
}
# Keep every GitHub asset below 2 GiB. Reassemble directly into the verified file.
PART = 1024 ** 3


def parts(name, filename, size):
    for index, start in enumerate(range(0, size, PART)):
        suffix = f'.part{index + 1}' if size > PART else ''
        yield name + '-' + filename + suffix, min(PART, size - start)


def present(name, cache, *, verify=False):
    for filename, size, digest in MODELS[name]:
        path = cache / name / filename
        try:
            if not path.is_file() or path.stat().st_size != size or (verify and not valid(path, size, digest)):
                return False
        except OSError:
            return False
    return True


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


def ensure(name, cache, legacy, *, progress=False, notify=None):
    directory = cache / name
    total = sum(row[1] for row in MODELS[name])
    completed = 0
    for filename, size, digest in MODELS[name]:
        target = directory / filename
        if valid(target, size, digest):
            completed += size
            continue
        tmp = None
        try:
            directory.mkdir(parents=True, exist_ok=True)
            if progress:
                print(f'Загружаем {name} · {filename} · {size / 1e6:.1f} МБ', flush=True, file=sys.stderr)
            with tempfile.NamedTemporaryFile(dir=directory, suffix='.part', delete=False) as out:
                tmp = Path(out.name)
                mark = 10
                for asset, length in parts(name, filename, size):
                    local = legacy / asset
                    offset = out.tell()
                    for attempt in range(3):
                        out.seek(offset)
                        out.truncate()
                        try:
                            with (local.open('rb') if local.is_file() else open_release(asset)) as src:
                                left = length
                                while left:
                                    chunk = src.read(min(1024 * 1024, left))
                                    if not chunk:
                                        raise OSError('short read')
                                    out.write(chunk)
                                    left -= len(chunk)
                                    if notify:
                                        notify(100 * (completed + out.tell()) / total)
                                    if progress and size > 10000000 and out.tell() * 100 >= mark * size:
                                        print(f'{mark}%', end=' ' if mark < 100 else '\n', flush=True, file=sys.stderr)
                                        mark += 10
                                if src.read(1):
                                    raise ModelError('Размер файла модели превышен.')
                            break
                        except (OSError, http.client.HTTPException):
                            if attempt == 2 or local.is_file():
                                raise
            if not valid(tmp, size, digest):
                raise ModelError('Не совпадает размер или SHA-256 файла ' + filename + '. Повторите Setup.')
            os.replace(tmp, target)
            completed += size
        except (OSError, ValueError, http.client.HTTPException):
            raise ModelError('Не удалось сохранить ' + filename + '. Проверьте место на диске и доступ к GitHub. '
                             'Для ручной установки см. README.') from None
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
    return directory
