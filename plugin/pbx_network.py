"""Optional per-connection routing for the one onlinePBX HTTPS origin."""
import contextlib
import functools
import http.client
import ipaddress
import json
import os
import socket
import ssl
import struct
import subprocess
import time
from pathlib import Path

HOST = 'api2.onlinepbx.ru'
LOCAL_PORT = 18443


class NetworkError(Exception):
    pass


@functools.lru_cache(maxsize=1)
def tls():
    import certifi
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    return context


@functools.lru_cache(maxsize=1)
def physical_adapter(_minute):
    # Only physical interfaces with a live IPv4 gateway. No route changes.
    ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    query = """
    $ErrorActionPreference = 'Stop'
    $active = (Get-NetAdapter -Physical | Where-Object Status -eq 'Up').ifIndex
    Get-NetIPConfiguration | Where-Object {
        $_.InterfaceIndex -in $active -and $_.IPv4DefaultGateway -and $_.IPv4Address
    } | Sort-Object { $_.NetIPv4Interface.InterfaceMetric + $_.IPv4DefaultGateway[0].RouteMetric } |
    Select-Object -First 1 @{n='idx';e={$_.InterfaceIndex}},@{n='ip';e={$_.IPv4Address[0].IPAddress}} |
    ConvertTo-Json -Compress
    """
    try:
        raw = subprocess.check_output([str(ps), '-NoProfile', '-NonInteractive', '-Command', query],
                                      stderr=subprocess.DEVNULL, timeout=12, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        info = json.loads(raw)
        index = int(info['idx'])
        addr = ipaddress.IPv4Address(info['ip'])
        if 0 < index < 2**32 and not (addr.is_loopback or addr.is_unspecified or addr.is_link_local):
            return index, str(addr)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        pass
    raise NetworkError('Нет доступного физического адаптера IPv4 с шлюзом. Проверьте Wi-Fi или Ethernet и доступ к PowerShell.')


def direct_socket(timeout):
    index, source = physical_adapter(int(time.monotonic() // 60))
    records = socket.getaddrinfo(HOST, 443, socket.AF_INET, socket.SOCK_STREAM)
    for *_, endpoint in records:
        if not ipaddress.IPv4Address(endpoint[0]).is_global:
            continue
        conn = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            conn.settimeout(timeout)
            # Windows IP_UNICAST_IF takes a DWORD in network byte order.
            conn.setsockopt(socket.IPPROTO_IP, getattr(socket, 'IP_UNICAST_IF', 31), struct.pack('!I', index))
            conn.bind((source, 0))
            conn.connect(endpoint)
            return conn
        except OSError:
            conn.close()
    physical_adapter.cache_clear()
    raise NetworkError('Нет прямого IPv4-доступа к onlinePBX. Проверьте DNS и правила Exit Node. '
                       'Если прямой выход запрещён, используйте согласованный шлюз.')


class RoutedHTTPS(http.client.HTTPSConnection):
    def __init__(self, mode, timeout):
        super().__init__(HOST, timeout=timeout, context=tls())
        self.mode = mode

    def connect(self):
        if self.mode == 'direct' and os.name == 'nt':
            raw = direct_socket(self.timeout)
        elif self.mode == 'local':
            raw = socket.create_connection(('127.0.0.1', LOCAL_PORT), self.timeout)
        else:
            raise NetworkError('Недоступный режим сети. Повторите Setup.')
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=HOST)
        except BaseException:
            raw.close()
            raise


def probe(mode):
    try:
        with contextlib.closing(RoutedHTTPS(mode, 8)) as conn:
            conn.connect()
    except socket.gaierror:
        raise NetworkError('DNS не нашёл api2.onlinepbx.ru. Проверьте DNS выбранного Exit Node.') from None
    except ssl.SSLError:
        raise NetworkError('Не удалось проверить TLS для api2.onlinepbx.ru. Проверьте сертификаты и дату.') from None
    except OSError:
        raise NetworkError('Нет связи с onlinePBX. Проверьте выбранный маршрут и локальный туннель.') from None


def routed_fetch(mode, req, limit, timeout):
    if req.host != HOST or req.type != 'https' or not req.selector.startswith('/'):
        raise NetworkError('Неожиданный адрес onlinePBX.')
    with contextlib.closing(RoutedHTTPS(mode, timeout)) as conn:
        conn.request(req.get_method(), req.selector, body=req.data, headers=dict(req.header_items()))
        with conn.getresponse() as resp:
            if not 200 <= resp.status < 300:
                raise NetworkError(f'Ошибка HTTP {resp.status}. Проверьте права доступа, IP и наличие записи.')
            return resp.read(limit + 1)
