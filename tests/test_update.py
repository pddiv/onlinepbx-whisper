"""Offline checks for downloads, old installations and PBX-only routing."""
import hashlib
import io
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'plugin'))
import onlinepbx as p
import whisper_files as w
import pbx_network as n


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old = Path(tmp.name) / 'old'
        self.cache = Path(tmp.name) / 'cache'
        self.old.mkdir()
        self.payload = b'test-model'
        self.filename = 'test.bin'
        self.target = self.cache / 'small' / self.filename
        lock = self.filename, len(self.payload), hashlib.sha256(self.payload).hexdigest()
        patcher = patch.dict(w.MODELS, small=(lock,))
        patcher.start()
        self.addCleanup(patcher.stop)

    def get(self):
        return w.ensure('small', self.cache, self.old) / self.filename

    def test_download_once(self):
        with patch.object(w, 'open_release', return_value=io.BytesIO(self.payload)) as read:
            self.assertEqual(self.get(), self.target)
            self.assertEqual(self.get().read_bytes(), self.payload)
            read.assert_called_once_with('small-'+self.filename)
            self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_import_old_without_network(self):
        (self.old / ('small-'+self.filename)).write_bytes(self.payload)
        with patch.object(w,'open_release') as read:
            self.assertEqual(self.get().read_bytes(), self.payload)
            self.assertTrue((self.old / ('small-'+self.filename)).exists())
            read.assert_not_called()

    def test_truncated_tampered_and_oversized(self):
        for data in (b'',self.payload[:-1],b'X'*len(self.payload),self.payload+b'!'):
            with patch.object(w,'open_release',return_value=io.BytesIO(data)):
                with self.assertRaises(w.ModelError):
                    self.get()
                self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_replace_bad_cache_and_reject_foreign_redirect(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b'bad')
        with patch.object(w,'open_release',return_value=io.BytesIO(self.payload)):
            self.assertEqual(self.get().read_bytes(),self.payload)
        for url in ('https://example.com', 'http://github.com','https://github.com@example.com'):
            with self.assertRaises(w.ModelError):
                w.GitHubRedirect().redirect_request(None,None,302,None,None,url)


    def test_split_and_validate(self):
        chunks = [self.payload[i:i+4] for i in range(0,len(self.payload),4)]
        with patch.object(w,'PART',4), patch.object(w,'open_release',side_effect=map(io.BytesIO,chunks)) as read:
            self.assertEqual(self.get().read_bytes(),self.payload)
            self.assertEqual([c.args[0] for c in read.call_args_list],
                             ['small-test.bin.part1','small-test.bin.part2','small-test.bin.part3'])
            self.assertTrue(w.present('small',self.cache,verify=True))

    def test_old_models_and_repetitions(self):
        with patch.object(p,'CONFIG') as config:
            config.read_text.return_value='{"model":"turbo"}'
            self.assertEqual(p.selection(),w.DEFAULT)
            config.read_text.return_value='{"model":"large-v3"}'
            self.assertEqual(p.selection(),'large-v3')
        p.check_repetition(['Да.']*8 + ['Хорошо, спасибо.']*2)
        with self.assertRaisesRegex(p.Problem,'повторы'):
            p.check_repetition(['Звонок в дверь!']*12)


class RoutingTests(unittest.TestCase):
    def test_direct_windows_adapter_and_network_byte_order(self):
        with patch.dict(n.os.environ, SystemRoot='test'), patch.object(subprocess,'check_output',
                return_value=b'{"idx":25,"ip":"192.168.1.5"}'), patch.object(socket,'getaddrinfo',
                return_value=[(2,1,6,'',('93.184.216.34',443))]), patch.object(socket,'socket') as factory:
            sock=n.direct_socket(7)
            sock.setsockopt.assert_called_once_with(socket.IPPROTO_IP,getattr(socket,'IP_UNICAST_IF',31),bytes([0,0,0,25]))
            sock.bind.assert_called_once_with(('192.168.1.5',0))
            sock.connect.assert_called_once_with(('93.184.216.34',443))
            self.assertIs(sock,factory.return_value)

    def test_no_fallback(self):
        with patch.object(p,'NETWORK','direct'), patch.object(n,'routed_fetch',side_effect=n.NetworkError('unreachable')), patch.object(p,'transport') as default:
            with self.assertRaisesRegex(p.Problem,'unreachable'):
                p.PBX('test.onpbx.ru').auth('dummy')
            default.assert_not_called()

    def test_tunnel_preserves_tls_name(self):
        with patch.object(n,'tls') as tls, patch.object(socket,'create_connection') as connect:
            n.probe('local')
            connect.assert_called_once_with(('127.0.0.1',18443),8)
            tls.return_value.wrap_socket.assert_called_once_with(connect.return_value,server_hostname='api2.onlinepbx.ru')

    def test_reject_wrong_hosts_and_redirects(self):
        with patch.object(n,'RoutedHTTPS') as connection:
            for url in ('https://github.com/','http://api2.onlinepbx.ru/'):
                with self.assertRaises(n.NetworkError):
                    n.routed_fetch('direct',p.request.Request(url),100,4)
            connection.assert_not_called()
            connection.return_value.getresponse.return_value.__enter__.return_value.status = 302
            with self.assertRaises(n.NetworkError):
                n.routed_fetch('local',p.request.Request('https://api2.onlinepbx.ru/test'),100,4)

    def test_no_key_request_on_failed_probe(self):
        with patch.object(p,'NETWORK','system'),patch.object(p.sys.stdin,'isatty',return_value=True), \
             patch.object(p,'domain',return_value='test.onpbx.ru'),patch('builtins.input',side_effect=['','','3']), \
             patch('builtins.print'), patch.object(n,'probe',side_effect=n.NetworkError('TLS failed')), \
             patch.object(p.getpass,'getpass') as key, patch.object(p,'writejson') as write:
            with self.assertRaisesRegex(p.Problem,'TLS failed'):
                p.setup()
            key.assert_not_called()
            write.assert_not_called()
