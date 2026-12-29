"""Offline checks for the adapter. No recordings or credentials in CI."""

import json
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'plugin'))
import onlinepbx as p

START = '2026-12-29T00:00:00+03:00'
END = '2026-12-30T00:00:00+03:00'
TIME = p.to_stamp(START)
DOMAIN = 'example.onpbx.ru'
UID = str(uuid.uuid4())


class OfflineTests(unittest.TestCase):
    def setUp(self):
        p.client.cache_clear()
        p.jobs.clear()

    def test_mcp_wire(self):
        items = [('initialize', {'protocolVersion':'2025-06-18'}), ('tools/list', {}),
                 ('tools/call', {'name':'pbx_status', 'arguments':{}})]
        packet = ''.join(json.dumps(dict(id=i,jsonrpc='2.0',method=m,params=a))+'\n'
                         for i, (m, a) in enumerate(items))
        run = subprocess.run([sys.executable, '-I', '-B', str(p.ROOT/'onlinepbx.py'), 'serve'],
                             capture_output=True, input=packet.encode(), check=True, timeout=15)
        init, tools, status = [json.loads(line)['result'] for line in run.stdout.splitlines()]
        self.assertEqual(init['serverInfo']['version'], p.VERSION)
        self.assertEqual({i['name'] for i in tools['tools']},
                         {'pbx_status', 'list_calls', 'get_transcripts'})
        self.assertTrue(json.loads(status['content'][0]['text'])['default_prompt'])

    def test_limits(self):
        for end in ['2026-12-30','2027-01-10T00:00:00Z',START]:
            with self.assertRaises(p.Problem):
                p.list_calls(START,end)
        for ids in [[],['bad'],[UID]*6]:
            with self.assertRaises(p.Problem):
                p.transcripts(ids)

    def test_scope(self):
        for url in ['http://api2.onlinepbx.ru/calls-records/download/a',
                    'https://other.example.com/download',
                    'https://api2.onlinepbx.ru@other.example.com/calls-records/download/a',
                    'file:///tmp/sample','https://api2.onlinepbx.ru/auth',
                    'https://api2.onlinepbx.ru/calls-records/download/../abc']:
            with self.assertRaises(p.Problem):
                p.checked_link(url)
        for d in ['abc.net','../../url','a.onpbx.ru/a','']:
            with self.assertRaises(p.Problem):
                p.domain_name(d)

    def test_fetch_and_cache(self):
        requests = []
        session = uuid.uuid4().hex
        def fake(req, limit, timeout=14):
            url = req.full_url
            requests.append(url)
            if url.endswith('/auth.json'):
                return json.dumps({'status':'1','data':{'key_id':'session','key':session}}).encode()
            if url.endswith('/search.json'):
                self.assertEqual(req.get_header('X-pbx-authentication'),'session:'+session)
                if len(requests)==2:
                    return b'{"isNotAuth":true}'
                if b'download=1' in req.data:
                    return b'{"status":"1","data":"https://api2.onlinepbx.ru/calls-records/download/test/rec.mp3"}'
                row = dict(uuid=UID,start_stamp=TIME,user_talk_time=54,accountcode='inbound',
                           caller_id_number='79990000000',
                           events=[dict(type='user',number='311',answered_stamp=TIME+2)])
                data = [row, row, {**row,'user_talk_time':0},
                        {**row,'uuid':str(uuid.uuid4()),'start_stamp':TIME+100},
                        {**row,'start_stamp':TIME+86400,'uuid':str(uuid.uuid4())},{}]
                return json.dumps(dict(status='1',data=data)).encode()
            self.assertFalse(req.has_header('X-pbx-authentication'))
            return b'simulated media'
        with patch.object(p, 'domain',return_value=DOMAIN), patch.object(p, 'secret',return_value=session), \
             patch.object(p, 'fetch',side_effect=fake), patch.object(p, 'ensure_model'), patch.object(p, 'local_audio',return_value={'text':'x'*19000}):
            x = p.list_calls(START, END, extension='311', limit=1)
            self.assertEqual((len(x['calls']),x['matched'],x['malformed'],x['next_offset']),(1,2,1,1))
            self.assertNotIn('79990000000',json.dumps(x))
            self.assertIsNone(p.list_calls(START,END,offset=1)['next_offset'])
            self.assertEqual(p.list_calls(START,END,extension='333')['matched'],0)
            self.assertEqual(p.list_calls(START,END,direction='outbound')['matched'],0)
            result = p.transcripts([UID,UID])['results'][0]
            self.assertEqual(result['status'],'ready')
            self.assertNotIn(session,json.dumps(result))
            tail = p.transcripts([UID],offset=result['next_offset'])['results'][0]
            self.assertEqual(len(tail['text']),1000)
            self.assertIsNone(tail['next_offset'])
            self.assertEqual(sum(u.endswith('rec.mp3') for u in requests),1)
