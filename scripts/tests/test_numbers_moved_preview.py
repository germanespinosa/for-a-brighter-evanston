"""Synthetic corrected Numbers Moved preview tests; not authorization."""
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

class NumbersMovedContentTests(unittest.TestCase):
    def test_record_required(self):
        from scripts.sandbox_check import load_numbers_moved_preview
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            load_numbers_moved_preview(None, None, 'origin/main', None)

    def test_source_corrections_keep_original_quotes_and_anchors(self):
        from scripts.sandbox_check import numbers_moved_corrected_source_problem
        for lang,name in [('en','articles/the-numbers-moved/index.html'),('es','es/articulos/las-cifras-cambiaron/index.html')]:
            text=(ROOT/name).read_text(encoding='utf-8')
            self.assertIsNone(numbers_moved_corrected_source_problem(text,lang))
            self.assertIsNotNone(numbers_moved_corrected_source_problem(text.replace('<blockquote>','<blockquote>changed ',1),lang))
            self.assertIsNotNone(numbers_moved_corrected_source_problem(text.replace('https://youtu.be/hTfg_XLChqE','https://example.invalid/',1),lang))
            self.assertIsNotNone(numbers_moved_corrected_source_problem(text+' extra',lang))

class SyntheticNumbersMovedGateTests(unittest.TestCase):
    """Disposable clone and synthetic record; remote refs remain real."""
    base='cc33f7a2f0812fed27e55383cc025cf254c4c3c3'
    hosted='31f1dc9dcd069d9753ca8542a03f399eb76bdc12'
    candidate='5cb21d64706df4a57072b010c877a7acfa449144'
    tree='76be65b2f4c4343c6c888cb4d8697cc425b65412'
    prior='8ca69da0ff4d95c8c0256d844f66e4d74ae00f328aad8993f95d8acb61d08948'
    checker='scripts/sandbox_check.py'
    test='scripts/tests/test_numbers_moved_preview.py'
    paths=['articles/the-numbers-moved/index.html','es/articulos/las-cifras-cambiaron/index.html','assets/css/numbers-moved-en.css','assets/css/numbers-moved-es.css','assets/img/numbers-moved/thumbnail-en.jpg','assets/img/numbers-moved/thumbnail-es.jpg','assets/img/numbers-moved/share-en.png','assets/img/numbers-moved/share-es.png']
    source={'actor':'FIXTURE','approval':'SYNTHETIC ONLY'}
    def git(self,*args):return subprocess.run(['git','-C',str(self.repo),*args],check=True,capture_output=True,text=True,env=self.env).stdout
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='numbers-moved-fixture-',dir=os.environ.get('TMPDIR'));self.addCleanup(self.tmp.cleanup);self.repo=Path(self.tmp.name)/'repo'
        self.env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',GIT_OPTIONAL_LOCKS='0',GIT_AUTHOR_NAME='Fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',GIT_COMMITTER_NAME='Fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git','clone','-q','--no-hardlinks','--no-checkout',str(ROOT),str(self.repo)],check=True,env=self.env,capture_output=True)
        self.git('remote','set-url','origin','git@github.com:germanespinosa/for-a-brighter-evanston.git');self.git('fetch','-q','--no-tags','origin','main:refs/remotes/origin/main');self.git('checkout','-qB','preview/numbers-moved-corrected-preview-local',self.candidate)
        for n in (self.checker,self.test):shutil.copyfile(ROOT/n,self.repo/n)
        checker=self.repo/self.checker;text=checker.read_text();token="NUMBERS_MOVED_SOURCE = '84766927bfdc72d9f0af3acdd25e6e491d488d74c3ed0e71c430e39463ad98ed'";self.assertIn(token,text)
        pin=hashlib.sha256(json.dumps(self.source,sort_keys=True,separators=(',',':')).encode()).hexdigest();checker.write_text(text.replace(token,"NUMBERS_MOVED_SOURCE = '"+pin+"'",1));self.git('add',self.checker,self.test);self.git('commit','-qm','synthetic Numbers Moved checker')
        self.head=self.git('rev-parse','HEAD').strip();self.record_path=Path(self.tmp.name)/'synthetic.json'
        p=Path('/home/german/.fabian/website-drafts/enrollment-1967-icons-4c473b9/checker-invocation-31f1dc9.private.txt');args=shlex.split(p.read_text().splitlines()[1]);self.previous=args[args.index('--letter-dates-preview-approval-file'):];self.assertEqual(len(self.previous),84)
    def record(self):
        return {'version':1,'purpose':'numbers-moved-preview','sandbox_id':'home-hearings-resources','source':self.source,'checkout':str(self.repo.resolve()),'base_commit':self.base,'hosted_commit':self.hosted,'candidate_commit':self.candidate,'candidate_tree':self.tree,'head_commit':self.git('rev-parse','HEAD').strip(),'previous_record_sha256':self.prior,'files':[{'path':n,'sha256':hashlib.sha256((self.repo/n).read_bytes()).hexdigest()} for n in self.paths+[self.checker,self.test]]}
    def write_record(self,r=None,mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if r is None else r));self.record_path.chmod(mode);return hashlib.sha256(self.record_path.read_bytes()).hexdigest()
    def loader(self,digest,base='origin/main'):
        code='from scripts.sandbox_check import load_numbers_moved_preview;import sys;load_numbers_moved_preview(sys.argv[1],sys.argv[2],sys.argv[3],None)'
        return subprocess.run([sys.executable,'-c',code,str(self.record_path),digest,base],cwd=self.repo,env=self.env,capture_output=True,text=True)
    def check(self,digest=None):
        args=[sys.executable,self.checker,'--base','origin/main',*self.previous]
        if digest is not None:args+=['--numbers-moved-preview-approval-file',str(self.record_path),'--numbers-moved-preview-review-sha256',digest]
        return subprocess.run(args,cwd=self.repo,env=self.env,capture_output=True,text=True)
    def test_full_checker_and_missing_authorization(self):
        result=self.check(self.write_record());self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertIn('BLOCKING (0)',result.stdout)
        result=self.check();self.assertNotEqual(result.returncode,0);self.assertIn('Numbers Moved content requires its separate exact preview record',result.stdout)
        self.previous=self.previous[:-4];result=self.check(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('1967 icon content requires its separate exact preview record',result.stdout)
    def test_bad_record_modes_and_old_chain(self):
        self.write_record();self.assertNotEqual(self.loader('0'*64).returncode,0)
        for key,value in [('source',{}),('base_commit','0'*40),('hosted_commit','0'*40),('candidate_tree','0'*40),('head_commit','0'*40),('previous_record_sha256','0'*64),('files',[])]:
            r=self.record();r[key]=value;self.assertNotEqual(self.loader(self.write_record(r)).returncode,0,key)
        result=self.loader(self.write_record(mode=0o644));self.assertNotEqual(result.returncode,0);self.assertIn('mode 0600',result.stderr)
        original=list(self.previous);copy=Path(self.tmp.name)/'bad-history.json'
        for index in (1,65,69,73,77,81):
            self.previous=list(original);copy.write_bytes(Path(original[index]).read_bytes()+b' ');copy.chmod(0o600);self.previous[index]=str(copy);self.previous[index+2]=hashlib.sha256(copy.read_bytes()).hexdigest()
            result=self.check(self.write_record());self.assertNotEqual(result.returncode,0,index);self.assertIn('historical',result.stdout)
    def test_untracked_hidden_index_stat_cache_and_wrong_base(self):
        digest=self.write_record();self.assertNotEqual(self.loader(digest,'HEAD').returncode,0);exclude=Path(self.tmp.name)/'exclude';exclude.write_text('ignored-fixture\n');self.git('config','core.excludesFile',str(exclude))
        for name in ('untracked-fixture','ignored-fixture'):
            p=self.repo/name;p.write_text('x');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('clean checkout',result.stderr);p.unlink()
        for flag,undo in (('--assume-unchanged','--no-assume-unchanged'),('--skip-worktree','--no-skip-worktree')):
            self.git('update-index',flag,'data/news.json');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('hidden index flags',result.stderr);self.git('update-index',undo,'data/news.json')
        p=self.repo/'README.md';self.git('config','core.trustctime','false');self.git('config','core.checkStat','minimal');os.utime(p,ns=(1600000000000000000,1600000000000000000));self.git('update-index','--refresh','--','README.md')
        old=p.read_bytes();st=p.stat();p.write_bytes(bytes([old[0]^1])+old[1:]);os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns));self.assertEqual(self.git('status','--porcelain=v1'),'')
        result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('tracked working bytes differ',result.stderr)
    def test_unrelated_paths_script_css_modes_symlink_merge(self):
        for name,kind in [('assets/js/enrollment-article.js','network'),('assets/css/campaign.css','content'),('README.md','mode'),('README.md','symlink')]:
            p=self.repo/name
            if kind=='content':p.write_bytes(p.read_bytes()+b'x')
            elif kind=='network':p.write_bytes(p.read_bytes()+b'fetch("https://example.invalid")')
            elif kind=='mode':p.chmod(0o755)
            else:p.unlink();p.symlink_to('/etc/hosts')
            self.git('add',name);self.git('commit','--amend','-qm','synthetic drift');result=self.loader(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('ten-path inventory mismatch',result.stderr);self.git('reset','--hard',self.head)
        tree=self.git('rev-parse','HEAD^{tree}').strip();other=self.git('commit-tree',tree,'-p',self.candidate,'-m','synthetic second').strip();merge=self.git('commit-tree',tree,'-p',self.candidate,'-p',other,'-m','synthetic merge').strip();self.git('reset','--hard',merge);result=self.loader(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('sole parents',result.stderr)
    def test_private_parent_symlink_and_generic_guards(self):
        digest=self.write_record();link=Path(self.tmp.name)/'link';link.symlink_to(self.record_path.parent,target_is_directory=True);real=self.record_path;self.record_path=link/real.name;result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('without symlinks',result.stderr);self.record_path=real
        checker=self.repo/self.checker;text=checker.read_text();marker='WARN_PATTERNS = [';self.assertIn(marker,text);checker.write_text(text.replace(marker,'UNSAFE.append((re.compile(r"Closing Dewey and Lincolnwood", re.I), "fixture unsafe marker"))\n'+marker,1));self.git('add',self.checker);self.git('commit','--amend','-qm','synthetic unsafe probe');result=self.check(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('generic HTML safety mismatch',result.stdout)
        from scripts.sandbox_check import scoped_css_problem
        for css in ('body{display:none}', '.numbers-moved-article + body{display:none}', '.numbers-moved-article x{background:url(https://example.invalid)}', '@import "https://example.invalid";'):
            self.assertIsNotNone(scoped_css_problem(css,'.numbers-moved-article'))

if __name__ == '__main__': unittest.main()
