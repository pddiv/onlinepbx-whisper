"""Use the unpacked Python and wheels, without accessing an account or real calls."""
import json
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
for name in pbx.MODELS:
    pbx.choose(name)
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
