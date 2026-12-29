import base64
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from scripts import publish as pub


class PublishTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name)/'binding.json'
        op = patch.object(pub, 'BINDING', self.file)
        op.start()
        self.addCleanup(op.stop)
        self.full = 'example/'+pub.NAME
        self.info = dict(id=123, full_name=self.full, private=True)

    def test_create_and_resume(self):
        gh = Mock()
        gh.api.side_effect = [None, self.info, self.info]
        self.assertEqual(pub.ensure_repo(gh,'example'), self.full)
        self.assertEqual(json.loads(self.file.read_text()), {'full_name':self.full,'id':123})
        self.assertTrue(gh.api.call_args_list[1].args[1]['private'])
        self.assertEqual(pub.ensure_repo(gh,'example'), self.full)
        with self.assertRaises(pub.Stop):
            pub.ensure_repo(gh,'different')

    def test_refuses_existing_public_or_replaced_repository(self):
        gh = Mock()
        gh.api.side_effect = [self.info,None,dict(self.info,private=False)]
        for _ in range(2):
            with self.assertRaises(pub.Stop):
                pub.ensure_repo(gh,'example')
            self.assertFalse(self.file.exists())
        self.file.write_text(json.dumps(dict(self.info,id=124)))
        gh.api.side_effect = [self.info]
        with self.assertRaises(pub.Stop):
            pub.ensure_repo(gh,'example')

    def test_git_does_not_log_token_or_use_it_in_argv(self):
        marker = 'not-an-actual-secret'
        auth = base64.b64encode(('x-access-token:'+marker).encode()).decode()
        with patch.object(subprocess,'run',return_value=subprocess.CompletedProcess(
                [],1,stdout=auth,stderr=marker)) as run:
            with self.assertRaises(pub.Stop) as raised:
                pub.git('push','origin','main',token=marker)
            for text in (str(raised.exception),str(run.call_args.args)):
                self.assertNotIn(marker,text)
                self.assertNotIn(auth,text)
            self.assertNotIn('GITHUB_TOKEN',run.call_args.kwargs['env'])
            self.assertNotIn('GIT_TRACE',run.call_args.kwargs['env'])

    def test_checks_assets(self):
        names = ['onlinePBX-'+target+'-1.0.0.zip'+suffix for target in
                 ('macOS-arm64','Windows-x64') for suffix in ('','.sha256')]
        assets = [dict(name=n,size=12,state='uploaded') for n in names]
        gh = Mock()
        with patch('builtins.print'):
            gh.api.return_value = dict(draft=False,assets=assets)
            pub.check_release(gh,self.full,'v1.0.0','fake')
            gh.api.return_value = dict(draft=False,assets=assets[:-1])
            with self.assertRaises(pub.Stop):
                pub.check_release(gh,self.full,'v1.0.0','fake')

    def test_bound_public_destination(self):
        info=dict(full_name='pddiv/onlinepbx-whisper',id=1516732184)
        self.file.write_text(json.dumps(info))
        gh=Mock()
        gh.api.return_value=dict(info,private=False,permissions={'push': True})
        with patch('builtins.print'):
            self.assertEqual(pub.ensure_repo(gh,'pddiv'), info['full_name'])
        gh.api.return_value['permissions']['push']=False
        with self.assertRaises(pub.Stop):
            pub.ensure_repo(gh,'pddiv')
