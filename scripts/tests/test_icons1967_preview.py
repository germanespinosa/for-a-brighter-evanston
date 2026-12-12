"""Synthetic 1967 icon preview gate tests; never human authorization."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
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

class IconContentTests(unittest.TestCase):
    def test_record_required(self):
        from scripts.sandbox_check import load_icons1967_preview
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            load_icons1967_preview(None, None, 'origin/main', None)

    def test_old_new_redirect_and_split_cache_script_bytes(self):
        from scripts.sandbox_check import served_icons1967_problem
        def blob(rev): return subprocess.check_output(['git', '-C', str(ROOT), 'show', rev + ':assets/js/enrollment-article.js'])
        old, new = blob('3bbde2d8feffbb8280bc1723afc2011078836916'), blob('4c473b90c3d6b5f4b2640d5a6f28ff4389019a4d')
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == '/redirect': self.send_response(302); self.send_header('Location','/script'); self.end_headers(); return
                self.send_response(200); self.end_headers(); self.wfile.write(new if '?' in self.path else old)
            def log_message(self,*args): pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler); thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        url='http://127.0.0.1:%s/script'%server.server_port
        self.assertIsNone(served_icons1967_problem(url,old))
        self.assertIsNotNone(served_icons1967_problem(url,new))
        self.assertIsNone(served_icons1967_problem(url+'?fresh=1',new))
        self.assertIsNotNone(served_icons1967_problem(url+'?fresh=1',old))
        self.assertIsNotNone(served_icons1967_problem(url.replace('/script','/redirect'),old))

    def test_exact_script_substitution(self):
        from scripts.sandbox_check import icons1967_script_matches
        def blob(rev): return subprocess.check_output(['git', '-C', str(ROOT), 'show', rev + ':assets/js/enrollment-article.js'])
        old, new = blob('3bbde2d8feffbb8280bc1723afc2011078836916'), blob('4c473b90c3d6b5f4b2640d5a6f28ff4389019a4d')
        self.assertTrue(icons1967_script_matches(old, new))
        self.assertFalse(icons1967_script_matches(old, old))
        self.assertFalse(icons1967_script_matches(old, new + b'fetch("https://example.invalid")'))

class SyntheticIconGateTests(unittest.TestCase):
    """Disposable clone and synthetic new record; real remote refs are not changed."""
    base='62f1508a4b160c0050220f8b5e43be139d70a982'
    hosted='3bbde2d8feffbb8280bc1723afc2011078836916'
    candidate='4c473b90c3d6b5f4b2640d5a6f28ff4389019a4d'
    tree='980980eb46b2ac012a6d13bafa494c662e5f7303'
    prior='5b0158f6a082e57d2ced103b9a294c2eb628b80508fbad10e0a7e20bc7407636'
    checker='scripts/sandbox_check.py'
    test='scripts/tests/test_icons1967_preview.py'
    script='assets/js/enrollment-article.js'
    source={'actor':'FIXTURE','approval':'SYNTHETIC ONLY'}
    def git(self,*args):return subprocess.run(['git','-C',str(self.repo),*args],check=True,capture_output=True,text=True,env=self.env).stdout
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='icons1967-fixture-',dir=os.environ.get('TMPDIR'));self.addCleanup(self.tmp.cleanup);self.repo=Path(self.tmp.name)/'repo'
        self.env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',GIT_OPTIONAL_LOCKS='0',GIT_AUTHOR_NAME='Fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',GIT_COMMITTER_NAME='Fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git','clone','-q','--no-hardlinks','--no-checkout',str(ROOT),str(self.repo)],check=True,env=self.env,capture_output=True)
        self.git('remote','set-url','origin','git@github.com:germanespinosa/for-a-brighter-evanston.git');self.git('fetch','-q','--no-tags','origin','main:refs/remotes/origin/main');self.git('checkout','-qB','review/enrollment-1967-icons-local',self.candidate)
        for name in (self.checker,self.test):shutil.copyfile(ROOT/name,self.repo/name)
        checker=self.repo/self.checker;text=checker.read_text();token="ICONS1967_SOURCE = '6f56e23bae71cb166dcc847edd0437bf0fde333d76d381567b8a1887b23bbd1b'";self.assertIn(token,text)
        pin=hashlib.sha256(json.dumps(self.source,sort_keys=True,separators=(',',':')).encode()).hexdigest();checker.write_text(text.replace(token,"ICONS1967_SOURCE = '"+pin+"'",1));self.git('add',self.checker,self.test);self.git('commit','-qm','synthetic icon checker')
        self.head=self.git('rev-parse','HEAD').strip();self.record_path=Path(self.tmp.name)/'synthetic.json'
        p=Path('/home/german/.fabian/website-drafts/combined-visual-303a9a8/checker-invocation-3bbde2d.private.txt');args=shlex.split(p.read_text().splitlines()[1]);self.previous=args[args.index('--letter-dates-preview-approval-file'):];self.assertEqual(len(self.previous),80)
    def record(self):
        return {'version':1,'purpose':'icons1967-preview','sandbox_id':'home-hearings-resources','source':self.source,'checkout':str(self.repo.resolve()),'base_commit':self.base,'hosted_commit':self.hosted,'candidate_commit':self.candidate,'candidate_tree':self.tree,'head_commit':self.git('rev-parse','HEAD').strip(),'previous_record_sha256':self.prior,'files':[{'path':n,'sha256':hashlib.sha256((self.repo/n).read_bytes()).hexdigest()} for n in (self.script,self.checker,self.test)]}
    def write_record(self,r=None,mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if r is None else r));self.record_path.chmod(mode);return hashlib.sha256(self.record_path.read_bytes()).hexdigest()
    def loader(self,digest):
        code='from scripts.sandbox_check import load_icons1967_preview;import sys;load_icons1967_preview(sys.argv[1],sys.argv[2],"origin/main",None)'
        return subprocess.run([sys.executable,'-c',code,str(self.record_path),digest],cwd=self.repo,env=self.env,capture_output=True,text=True)
    def check(self,digest=None):
        args=[sys.executable,self.checker,'--base','origin/main',*self.previous]
        if digest is not None:args+=['--icons1967-preview-approval-file',str(self.record_path),'--icons1967-preview-review-sha256',digest]
        return subprocess.run(args,cwd=self.repo,env=self.env,capture_output=True,text=True)
    def test_full_checker_and_missing_authorizations(self):
        result=self.check(self.write_record());self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertIn('BLOCKING (0)',result.stdout)
        result=self.check();self.assertNotEqual(result.returncode,0);self.assertIn('1967 icon content requires its separate exact preview record',result.stdout)
        self.previous=self.previous[:-4];result=self.check(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('Combined visual content requires its separate exact preview record',result.stdout)
    def test_bad_record_source_inventory_mode_and_old_chain(self):
        self.write_record();self.assertNotEqual(self.loader('0'*64).returncode,0)
        for key,value in [('source',{}),('base_commit','0'*40),('hosted_commit','0'*40),('candidate_tree','0'*40),('head_commit','0'*40),('previous_record_sha256','0'*64),('files',[])]:
            r=self.record();r[key]=value;self.assertNotEqual(self.loader(self.write_record(r)).returncode,0,key)
        result=self.loader(self.write_record(mode=0o644));self.assertNotEqual(result.returncode,0);self.assertIn('mode 0600',result.stderr)
        original=list(self.previous);copy=Path(self.tmp.name)/'bad-history.json'
        for index in (1,65,69,73,77):
            self.previous=list(original);copy.write_bytes(Path(original[index]).read_bytes()+b' ');copy.chmod(0o600);self.previous[index]=str(copy);self.previous[index+2]=hashlib.sha256(copy.read_bytes()).hexdigest()
            result=self.check(self.write_record());self.assertNotEqual(result.returncode,0,index);self.assertIn('historical',result.stdout)
    def test_untracked_ignored_hidden_and_stat_cache(self):
        digest=self.write_record();exclude=Path(self.tmp.name)/'exclude';exclude.write_text('ignored-fixture\n');self.git('config','core.excludesFile',str(exclude))
        for name in ('untracked-fixture','ignored-fixture'):
            p=self.repo/name;p.write_text('x');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('clean checkout',result.stderr);p.unlink()
        for flag,undo in (('--assume-unchanged','--no-assume-unchanged'),('--skip-worktree','--no-skip-worktree')):
            self.git('update-index',flag,'data/news.json');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('hidden index flags',result.stderr);self.git('update-index',undo,'data/news.json')
        p=self.repo/'README.md';self.git('config','core.trustctime','false');self.git('config','core.checkStat','minimal');os.utime(p,ns=(1600000000000000000,1600000000000000000));self.git('update-index','--refresh','--','README.md')
        old=p.read_bytes();st=p.stat();p.write_bytes(bytes([old[0]^1])+old[1:]);os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns));self.assertEqual(self.git('status','--porcelain=v1'),'')
        result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('tracked working bytes differ',result.stderr)
    def test_unrelated_css_page_script_modes_symlink_merge(self):
        for name,kind in [('assets/css/enrollment-article.css','content'),('articles/yes-enrollment-is-down/index.html','content'),(self.script,'network'),('README.md','mode'),('README.md','symlink')]:
            p=self.repo/name
            if kind=='content':p.write_bytes(p.read_bytes()+b'x')
            elif kind=='network':p.write_bytes(p.read_bytes()+b'fetch("https://example.invalid")')
            elif kind=='mode':p.chmod(0o755)
            else:p.unlink();p.symlink_to('/etc/hosts')
            self.git('add',name);self.git('commit','--amend','-qm','synthetic drift');result=self.loader(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('three-path inventory mismatch',result.stderr);self.git('reset','--hard',self.head)
        tree=self.git('rev-parse','HEAD^{tree}').strip();other=self.git('commit-tree',tree,'-p',self.candidate,'-m','synthetic second').strip();merge=self.git('commit-tree',tree,'-p',self.candidate,'-p',other,'-m','synthetic merge').strip();self.git('reset','--hard',merge);result=self.loader(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('sole parents',result.stderr)
    def test_private_parent_symlink_and_generic_html_safety(self):
        digest=self.write_record();link=Path(self.tmp.name)/'link';link.symlink_to(self.record_path.parent,target_is_directory=True);real=self.record_path;self.record_path=link/real.name;result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('without symlinks',result.stderr);self.record_path=real
        checker=self.repo/self.checker;text=checker.read_text();marker='WARN_PATTERNS = [';self.assertIn(marker,text);checker.write_text(text.replace(marker,'UNSAFE.append((re.compile(r"Yes, enrollment is down", re.I), "fixture unsafe marker"))\n'+marker,1));self.git('add',self.checker);self.git('commit','--amend','-qm','synthetic unsafe probe');result=self.check(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('adds fixture unsafe marker',result.stdout)

if __name__ == '__main__': unittest.main()
