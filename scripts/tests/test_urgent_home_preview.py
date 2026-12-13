"""Fail-closed checks for the urgent bilingual homepage preview."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]

class UrgentHomeUnitTests(unittest.TestCase):
    def test_private_record_required(self):
        from scripts.sandbox_check import load_urgent_home_preview
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            load_urgent_home_preview(None, None, 'origin/main', None)

    def test_generic_template_safety_still_catches_active_content(self):
        from scripts.sandbox_check import template_hazards
        before = (ROOT / '_includes/pages/home.html').read_text()
        for unsafe in ('<script>fetch("https://invalid.example")</script>', '<img src=x onerror=alert(1)>', '<a href="javascript:alert(1)">x</a>', '<iframe src="https://invalid.example"></iframe>', '<form action="https://invalid.example"></form>'):
            self.assertTrue(template_hazards(before + unsafe) - template_hazards(before), unsafe)

class SyntheticUrgentHomeTests(unittest.TestCase):
    """Synthetic source only. Original 22 records remain unchanged."""
    candidate='3fda595a74a252b583d2bc8dd3792d8b5eed4e75';tree='aa47c8b7a246915a1d959e6a180adb767d74a33e'
    hosted='76f808aee0c1fde8b85bcc6580e1de45df10ba1a';main='608276a267a0436a2f20516a0492f1f2fa6cf8b5'
    previous='9b6688680d3c8018ea4d7ef5c7cbf3777572365b0ebd50cfb94203065fb42448'
    page='_includes/pages/home.html';checker='scripts/sandbox_check.py';test='scripts/tests/test_urgent_home_preview.py'
    def git(self,*args):
        return subprocess.run(['git','-C',str(self.repo),*args],env=self.env,check=True,capture_output=True,text=True).stdout
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='urgent-home-synthetic-',dir=os.environ.get('TMPDIR'));self.addCleanup(self.tmp.cleanup)
        self.repo=Path(self.tmp.name)/'repo';self.env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',GIT_OPTIONAL_LOCKS='0',GIT_AUTHOR_NAME='Synthetic Fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',GIT_COMMITTER_NAME='Synthetic Fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git','clone','-q','--no-hardlinks','--no-checkout',str(ROOT),str(self.repo)],env=self.env,check=True,capture_output=True)
        self.git('remote','set-url','origin','git@github.com:germanespinosa/for-a-brighter-evanston.git');self.git('fetch','-q','--no-tags','origin','main:refs/remotes/origin/main');self.git('checkout','-qB','preview/urgent-home-preview-local',self.candidate)
        for path in (self.checker,self.test):shutil.copyfile(ROOT/path,self.repo/path)
        checker=self.repo/self.checker;data=checker.read_text();prefix="URGENT_HOME_SOURCE = '";self.assertEqual(data.count(prefix),1);a,b=data.split(prefix,1);old,b=b.split("'",1);self.assertEqual(len(old),64)
        checker.write_text(a+prefix+hashlib.sha256(b'{}').hexdigest()+"'"+b);self.git('add',self.checker,self.test);self.git('commit','-qm','synthetic urgent homepage gate');self.head=self.git('rev-parse','HEAD').strip();self.record_path=Path(self.tmp.name)/'SYNTHETIC-approval.json'
        inv=Path('/home/german/.fabian/website-drafts/numbers-moved-corrected-5cb21d6/checker-invocation-76f808a.private.txt');a=shlex.split(inv.read_text().splitlines()[1]);self.previous_args=a[a.index('--letter-dates-preview-approval-file'):];self.assertEqual(len(self.previous_args),88)
    def record(self):
        return {'version':1,'purpose':'urgent-home-preview','sandbox_id':'home-hearings-resources','source':{},'checkout':str(self.repo.resolve()),'base_commit':self.main,'hosted_commit':self.hosted,'candidate_commit':self.candidate,'candidate_tree':self.tree,'head_commit':self.git('rev-parse','HEAD').strip(),'previous_record_sha256':self.previous,'files':[{'path':p,'sha256':hashlib.sha256((self.repo/p).read_bytes()).hexdigest()} for p in (self.page,self.checker,self.test)]}
    def write_record(self,record=None,mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if record is None else record));self.record_path.chmod(mode);return hashlib.sha256(self.record_path.read_bytes()).hexdigest()
    def loader(self,digest,base='origin/main'):
        code='from scripts.sandbox_check import load_urgent_home_preview;import sys;load_urgent_home_preview(sys.argv[1],sys.argv[2],sys.argv[3],None)'
        return subprocess.run([sys.executable,'-c',code,str(self.record_path),digest,base],cwd=self.repo,env=self.env,capture_output=True,text=True)
    def check(self,digest=None,url=False):
        args=[sys.executable,self.checker,'--base','origin/main',*self.previous_args]
        if url:args+=['--url','https://forabrighterevanston.org/sandbox/home-hearings-resources/']
        if digest is not None:args+=['--urgent-home-preview-approval-file',str(self.record_path),'--urgent-home-preview-review-sha256',digest]
        return subprocess.run(args,cwd=self.repo,env=self.env,capture_output=True,text=True)
    def test_full_chain_and_required_authorization(self):
        result=self.check(self.write_record());self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertIn('BLOCKING (0)',result.stdout);self.assertIn('PREVIEW ONLY',result.stdout)
        result=self.check();self.assertNotEqual(result.returncode,0);self.assertIn('Urgent homepage preview requires its separate exact preview record',result.stdout)
        self.previous_args=self.previous_args[:-4];result=self.check(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('Numbers Moved content requires its separate exact preview record',result.stdout)
    def test_hosted_parent_and_original_metadata(self):
        result=self.check(self.write_record(),url=True);self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertIn('BLOCKING (0)',result.stdout);self.assertIn('Hosted checks refer to the currently hosted parent',result.stdout)
    def test_record_source_mode_history_and_origin(self):
        self.write_record();self.assertNotEqual(self.loader('0'*64).returncode,0)
        for key,value in [('source',{'actor':'SYNTHETIC'}),('base_commit','0'*40),('hosted_commit','0'*40),('candidate_tree','0'*40),('head_commit','0'*40),('previous_record_sha256','0'*64),('files',[])]:
            r=self.record();r[key]=value;self.assertNotEqual(self.loader(self.write_record(r)).returncode,0,key)
        result=self.loader(self.write_record(mode=0o644));self.assertNotEqual(result.returncode,0);self.assertIn('mode 0600',result.stderr)
        digest=self.write_record();self.assertNotEqual(self.loader(digest,'HEAD').returncode,0);self.git('remote','set-url','--push','origin','git@example.invalid:wrong/repo.git');self.assertNotEqual(self.loader(digest).returncode,0);self.git('remote','set-url','--push','origin','git@github.com:germanespinosa/for-a-brighter-evanston.git')
        link=Path(self.tmp.name)/'symlink';link.symlink_to(self.record_path.parent,target_is_directory=True);real=self.record_path;self.record_path=link/real.name;self.assertNotEqual(self.loader(digest).returncode,0);self.record_path=real
        copy=Path(self.tmp.name)/'bad-history.json';copy.write_bytes(Path(self.previous_args[-3]).read_bytes()+b' ');copy.chmod(0o600);self.previous_args[-3]=str(copy);self.previous_args[-1]=hashlib.sha256(copy.read_bytes()).hexdigest();result=self.check(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('historical Numbers Moved record pin mismatch',result.stdout)
    def test_untracked_ignored_index_and_extra_paths(self):
        digest=self.write_record();exclude=Path(self.tmp.name)/'exclude';exclude.write_text('ignored-fixture\n');self.git('config','core.excludesFile',str(exclude))
        for name in ('untracked-fixture','ignored-fixture'):
            path=self.repo/name;path.write_text('x');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('clean checkout',result.stderr);path.unlink()
        for flag,undo in (('--assume-unchanged','--no-assume-unchanged'),('--skip-worktree','--no-skip-worktree')):
            self.git('update-index',flag,'data/news.json');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('hidden index flags',result.stderr);self.git('update-index',undo,'data/news.json')
        path=self.repo/'README.md';self.git('config','core.trustctime','false');self.git('config','core.checkStat','minimal');os.utime(path,ns=(1600000000000000000,1600000000000000000));self.git('update-index','--refresh','--','README.md');original=path.read_bytes();st=path.stat();path.write_bytes(bytes([original[0]^1])+original[1:]);os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns));self.assertEqual(self.git('status','--porcelain=v1'),'');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('tracked working bytes differ',result.stderr);path.write_bytes(original);os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
        for name,kind in [(self.page,'unsafe'),('assets/css/campaign.css','css'),('assets/js/letter-content.js','network'),('README.md','mode'),('README.md','symlink')]:
            path=self.repo/name
            if kind=='unsafe':path.write_bytes(path.read_bytes()+b'<script>fetch("https://invalid.example")</script>')
            elif kind=='css':path.write_bytes(path.read_bytes()+b'body{background:url(https://invalid.example)}')
            elif kind=='network':path.write_bytes(path.read_bytes()+b'fetch("https://invalid.example")')
            elif kind=='mode':path.chmod(0o755)
            else:path.unlink();path.symlink_to('/etc/hosts')
            self.git('add',name);self.git('commit','--amend','-qm','synthetic drift');result=self.loader(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('three-path inventory mismatch',result.stderr);self.git('reset','--hard',self.head)

if __name__ == '__main__':unittest.main()
