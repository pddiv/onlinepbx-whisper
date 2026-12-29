"""Use the unpacked Python and wheels, without accessing an account or real calls."""
import json
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root))
import onlinepbx as pbx
import installer_core as setup
import tempfile
assert setup.installed(root)==pbx.VERSION
subprocess.run([str(root/setup.LAUNCHER),'--self-test'],cwd=root,timeout=55,check=True)
setup.probe_tools(root)
with tempfile.TemporaryDirectory(dir=root.parent) as scratch:
    old=Path(scratch)/'PBX office'
    (old/setup.PYTHON).parent.mkdir(parents=True)
    (old/setup.PYTHON).touch()
    (old/'SKILL.md').touch()
    (old/'prompt.txt').write_text('Правила отдела',encoding='utf-8')
    (old/'onlinepbx.py').write_text("VERSION = '1.2.0'\n# OnlinePBXLocal onlinepbx-local-v1")
    backup=setup.install(old,lambda *args:None)
    assert setup.installed(old)==pbx.VERSION and setup.installed(backup)=='1.2.0'
    assert (old/'prompt.txt').read_text('utf-8')=='Правила отдела'
    assert setup.destination()==old.resolve()
    setup.probe_tools(old)
print('Graphical Setup, upgrade over previous version and MCP tools OK')
import miniaudio
import numpy

assert pbx.vault().priority > 0
pbx.transport()
if sys.platform == 'win32':
    setup.start_menu(root,root.parent)
    assert (root.parent/'onlinePBX.lnk').is_file()
    import socket
    import struct
    # Exercise the native Windows socket option without contacting the PBX.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.IPPROTO_IP, getattr(socket, 'IP_UNICAST_IF', 31), struct.pack('!I', 1))
        s.bind(('127.0.0.1', 0))
    print('Windows IPv4 interface binding OK')
import io
import wave
import onnxruntime
onnxruntime.disable_telemetry_events()
from faster_whisper.vad import get_speech_timestamps

assert not list(root.rglob('model.bin'))
assert not list(root.rglob('*rnnt*.onnx'))
tone = (numpy.sin(numpy.arange(32000) * 2 * numpy.pi * 450 / 16000) * 0.2).astype('float32')
assert not get_speech_timestamps(tone)
for name in pbx.MODELS:
    pbx.choose(name)
    assert not pbx.status()['model_present']
    pbx.ensure_model(progress=True)
    pbx.checkmodel()
    pbx.model.cache_clear()
    engine = pbx.model(name)
    if name == 'large-v3':
        # Run a real encoder/decoder pass independently of the speech gate.
        list(engine.transcribe(tone, language='ru', beam_size=1, temperature=0.0)[0])
    else:
        assert isinstance(engine.recognize(tone,language='ru'),str)
    assert not list(pbx.speech(tone))
    print('Loaded and tested', name)
    del engine
    pbx.model.cache_clear()
pbx.choose(pbx.selection())
buf=io.BytesIO()
with wave.open(buf,'wb') as f:
    f.setparams((1,2,16000,0,'NONE',''))
    f.writeframes((tone*32767).astype('<i2').tobytes())
assert 'Разборчивой речи' in pbx.local_audio(buf.getvalue())['error']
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
