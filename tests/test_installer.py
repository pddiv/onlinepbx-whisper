"""Exercise the GUI backend without a desktop, credentials or Internet."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'plugin'))
import installer_core as s


def fixture(folder,version):
    for name in (s.PYTHON,s.GUI,s.LAUNCHER,'installer.py','SKILL.md','prompt.txt','onlinepbx.py'):
        path=folder/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('',encoding='utf8')
    (folder/'onlinepbx.py').write_text(f"VERSION = '{version}'\n# OnlinePBXLocal onlinepbx-local-v1")
    (folder/'prompt.txt').write_text('Правила '+version,encoding='utf8')


class InstallerTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base=Path(temp.name)
        self.folder=self.base/'Отдел продаж'
        self.root=self.base/'source'
        fixture(self.root,s.pbx.VERSION)
        fixture(self.folder,'1.2.0')
        self.record={'name':'custom','enabled':True,'transport':{'type':'stdio','command':str(self.folder/s.PYTHON),
                                                                'args':s.command(self.folder,'serve')[1:]}}
        for k,v in [('DATA',self.base/'data'),('ROOT',self.root),('MARKER',self.base/'data/installation.json')]:
            item=patch.object(s,k,v)
            item.start()
            self.addCleanup(item.stop)

    def test_upgrade_preserves_prompt_and_settings(self):
        with patch.object(s,'run'),patch.object(s,'probe_tools'),patch.object(s.pbx,'writejson',wraps=s.pbx.writejson) as write:
            backup=s.install(self.folder,lambda *args:None)
            self.assertEqual(s.installed(backup),'1.2.0')
            self.assertEqual(s.installed(self.folder),s.pbx.VERSION)
            self.assertEqual(s.destination(),self.folder.resolve())
            self.assertEqual((self.folder/'prompt.txt').read_text('utf8'),'Правила 1.2.0')
            self.assertEqual(write.call_count,1)
            self.assertEqual(write.call_args.args[0],s.MARKER)

    def test_rollback(self):
        with patch.object(s,'run'),patch.object(s,'probe_tools',side_effect=s.Problem('MCP')):
            with self.assertRaises(s.Problem):
                s.install(self.folder,lambda *args:None)
        self.assertEqual(s.installed(self.folder),'1.2.0')
        self.assertFalse(s.MARKER.exists())

    def test_reject_unrelated_or_newer(self):
        other=self.base/'other'
        other.mkdir()
        (other/'personal.txt').touch()
        for folder in (other,self.base,s.DATA):
            with self.assertRaises(s.Problem):s.validate_target(folder)
        fixture(self.folder,'10.0.0')
        with self.assertRaises(s.Problem):s.validate_target(self.folder)

    def test_older_and_foreign_releases(self):
        name=f'onlinePBX-{s.PLATFORM}-1.10.0.zip'
        asset={'name':name,'browser_download_url':f'https://github.com/{s.REPO}/releases/download/v1.10.0/'+name,
               'size':123,'digest':'sha256:'+'a'*64,'state':'uploaded'}
        release={'tag_name':'v1.10.0','assets':[asset]}
        self.assertEqual(s.metadata(release,'1.9.0')[0],'1.10.0')
        self.assertIsNone(s.metadata(release,'1.10.1'))
        asset['browser_download_url']='https://example.org/'+name
        with self.assertRaises(s.Problem):s.metadata(release,'1.9.0')

    def test_bad_digest(self):
        with patch.object(s,'remote',return_value=io.BytesIO(b'bad')):
            with self.assertRaisesRegex(s.Problem,'SHA-256'):
                s.download(('9.0.0','url','0'*64,3),lambda *a:None)
        self.assertFalse(list(s.DATA.iterdir()))

    def test_unpack(self):
        packed=io.BytesIO()
        with zipfile.ZipFile(packed,'w') as z:
            for f in self.root.rglob('*'):
                if f.is_file():z.write(f,'onlinePBX-'+s.PLATFORM+'/'+f.relative_to(self.root).as_posix())
        folder=s.extract(io.BytesIO(packed.getvalue()),self.base,s.pbx.VERSION)
        self.assertEqual(s.installed(folder),s.pbx.VERSION)
        bad=io.BytesIO()
        with zipfile.ZipFile(bad,'w') as z:z.writestr('onlinePBX-'+s.PLATFORM+'/../unexpected','x')
        with self.assertRaises(s.Problem):s.extract(io.BytesIO(bad.getvalue()),self.base,s.pbx.VERSION)
        self.assertFalse((self.base/'unexpected').exists())

    @patch.object(s,'probe_tools')
    def test_existing_manual_server_is_not_registered_twice(self,probe):
        with patch.object(s,'cli',return_value=json.dumps([self.record])) as cli:
            self.assertEqual(s.old_folder(s.entries('codex')),self.folder.resolve())
            self.assertIn('Codex',s.connect(self.folder,exe='codex'))
            self.assertTrue(all(c.args[1:] == ('mcp','list','--json') for c in cli.call_args_list))
            self.record['enabled']=False
            cli.return_value=json.dumps([self.record])
            with self.assertRaises(s.Problem):s.connect(self.folder,exe='codex')

    @patch.object(s,'probe_tools')
    def test_require_active_server_after_registration(self,probe):
        with patch.object(s,'cli',return_value='[]') as cli:
            with self.assertRaises(s.Problem):s.connect(self.folder,exe='codex')
            self.assertEqual(cli.call_count,4)
        with patch.object(s,'cli',side_effect=['[]','',json.dumps([self.record])]) as cli:
            self.assertIn('Codex',s.connect(self.folder,direct=True,exe='codex'))
            self.assertEqual(cli.call_args_list[1].args[1:5],('mcp','add','onlinepbx','--'))
