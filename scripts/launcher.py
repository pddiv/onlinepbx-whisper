"""Build a windowed launcher using OS tools, without a second Python runtime."""
import os
from pathlib import Path
import plistlib
import struct
import subprocess
import zlib


def icon():
    # Rounded blue tile and five mint waveform bars. PNG pixels are RGBA.
    def chunk(kind,data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
    buf=bytearray()
    for y in range(256):
        buf.append(0)
        for x in range(256):
            dx=max(0,abs(x-128)-60)
            dy=max(0,abs(y-128)-60)
            if dx*dx+dy*dy>54**2:
                buf.extend((0,0,0,0))
            elif any((x-128-i*32)**2+max(0,abs(y-128)-h)**2<=10**2
                     for i,h in zip(range(-2,3),(15,39,67,31,19))):
                buf.extend((112,244,217,255))
            else:
                buf.extend((18,60-y//10,136-y//4,255))
    header=struct.pack('>2I5B',256,256,8,6,0,0,0)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+chunk(b'IDAT',zlib.compress(buf))+chunk(b'IEND',b'')


def create(target,stage,version):
    png=icon()
    (stage/'icon.png').write_bytes(png)
    if target=='mac':
        app=stage/'Setup.app/Contents'
        (app/'MacOS').mkdir(parents=True)
        (app/'Resources').mkdir()
        meta=dict(CFBundleIdentifier='local.onlinepbx.setup',CFBundleName='onlinePBX',
                  CFBundleExecutable='Setup',CFBundleIconFile='AppIcon.icns',
                  CFBundlePackageType='APPL',CFBundleShortVersionString=version,
                  CFBundleVersion=version,LSMinimumSystemVersion='14.0',NSHighResolutionCapable=True)
        (app/'Info.plist').write_bytes(plistlib.dumps(meta))
        (app/'Resources/AppIcon.icns').write_bytes(struct.pack('>4sI4sI',b'icns',len(png)+16,b'ic08',len(png)+8)+png)
        exe=app/'MacOS/Setup'
        exe.write_text("""#!/bin/sh
cd "$(dirname "$0")/../../.." || exit 1
exec ./python/bin/python3.12 -I -B -X utf8 ./installer.py "$@"
""",encoding='utf-8')
        exe.chmod(0o755)
    else:
        if os.name!='nt':
            raise RuntimeError('Build Setup.exe on Windows with the .NET Framework C# compiler.')
        ico=stage.parent/'icon.ico'
        ico.write_bytes(struct.pack('<3H4B2H2I',0,1,1,0,0,0,0,1,32,len(png),22)+png)
        compiler=Path(os.environ['SystemRoot'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        subprocess.run([str(compiler),'/nologo','/codepage:65001','/target:winexe','/optimize+','/platform:x64',
                        '/reference:System.Windows.Forms.dll','/win32icon:'+str(ico),
                        '/out:'+str(stage/'Setup.exe'),str(Path(__file__).with_name('Setup.cs'))],check=True)
