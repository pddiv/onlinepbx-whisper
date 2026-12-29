"""Use the unpacked Python and wheels, without accessing an account or real calls."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root))
import onlinepbx as pbx
import miniaudio
import numpy

assert pbx.vault().priority > 0
pbx.transport()
if sys.platform == 'win32':
    import socket
    import struct
    # Exercise the native Windows socket option without contacting the PBX.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.IPPROTO_IP, getattr(socket, 'IP_UNICAST_IF', 31), struct.pack('!I', 1))
        s.bind(('127.0.0.1', 0))
    print('Windows IPv4 interface binding OK')
assert not list(root.rglob('*.bin'))
for name,(filename,size,digest) in pbx.MODELS.items():
    pbx.choose(name)
    assert not pbx.MODEL_FILE.exists()
    local = Path(sys.argv[2]) / filename
    if local.is_file():
        (root/'models').mkdir(exist_ok=True)
        shutil.copyfile(local, root/'models'/filename)
    pbx.ensure_model(progress=True)
    pbx.checkmodel()
    pbx.ensure_model()
    pbx.model.cache_clear()
    pbx.model()
    print('Loaded', name)
spec = pbx.prepare()
req = [
    {'id':1, 'jsonrpc':'2.0', 'method':'initialize','params':{'protocolVersion':'2025-06-18'}},
    {'jsonrpc':'2.0','method':'notifications/initialized'},
    {'id':2,'jsonrpc':'2.0','method':'tools/list'},
    {'id':3,'jsonrpc':'2.0','method':'tools/call','params':{'name':'pbx_status','arguments':{}}},
]
run = subprocess.run([spec['command'], *spec['args']], cwd=root, capture_output=True,
                     input=b''.join(json.dumps(x).encode()+b'\n' for x in req), check=True, timeout=50)
init, tools, result = [json.loads(x)['result'] for x in run.stdout.splitlines()]
assert init['serverInfo']['version'] == pbx.VERSION
assert {x['name'] for x in tools['tools']} == set(pbx.methods)
assert json.loads(result['content'][0]['text'])['model_present']
print('MCP stdio and both models OK')
