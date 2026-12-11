"""Synthetic combined visual preview gate tests; not human authorization."""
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

class VisualContentTests(unittest.TestCase):
    def test_record_required(self):
        from scripts.sandbox_check import load_visual_preview
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            load_visual_preview(None, None, 'origin/main', None)

    def test_exact_candidate_and_unsafe_mutation(self):
        from scripts.sandbox_check import visual_content_matches
        old, new = '690437706fdb553e081cfee541e9929462776023', '303a9a89231e32914c79cd42794989190e29df71'
        paths = ['articles/the-kids-this-plan-overlooks/index.html', 'es/articulos/los-ninos-que-este-plan-pasa-por-alto/index.html', 'articles/yes-enrollment-is-down/index.html', 'assets/css/enrollment-article.css']
        def blob(rev, path): return subprocess.check_output(['git', '-C', str(ROOT), 'show', rev + ':' + path])
        before = {p: blob(old,p) for p in paths}; after = {p: blob(new,p) for p in paths}
        self.assertTrue(visual_content_matches(before, after))
        bad = dict(after); bad[paths[-1]] += b' body{display:none}'
        self.assertFalse(visual_content_matches(before, bad))
        bad = dict(after); bad[paths[0]] += b'<script>alert(1)</script>'
        self.assertFalse(visual_content_matches(before, bad))

class SyntheticVisualGateTests(unittest.TestCase):
    """Synthetic record only; disposable clone observes the real origin refs."""
    base = '8bdf5faff5086487da29ce9ea80bdd9f24d628d1'
    hosted = '690437706fdb553e081cfee541e9929462776023'
    candidate = '303a9a89231e32914c79cd42794989190e29df71'
    tree = 'a11ff284d3105b5eb39c63484c8d0bb78eeec5a5'
    prior_digest = '4a1c5dd63139ba40ca13485a1ddeb7f5a1c7efb02a20363ac8aab8590a4ba9d8'
    checker = 'scripts/sandbox_check.py'
    test = 'scripts/tests/test_visual_preview.py'
    paths = ['articles/the-kids-this-plan-overlooks/index.html', 'es/articulos/los-ninos-que-este-plan-pasa-por-alto/index.html', 'articles/yes-enrollment-is-down/index.html', 'assets/css/enrollment-article.css']
    fixture_source = {'actor': 'FIXTURE', 'approval': 'SYNTHETIC ONLY'}

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True, capture_output=True, text=True, env=self.env).stdout

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='visual-fixture-', dir=os.environ.get('TMPDIR')); self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0', GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid', GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=self.env, capture_output=True)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git'); self.git('fetch', '-q', '--no-tags', 'origin', 'main:refs/remotes/origin/main')
        self.git('checkout', '-qB', 'review/kids-clear-background-local', self.candidate)
        for n in (self.checker, self.test): shutil.copyfile(ROOT / n, self.repo / n)
        checker = self.repo / self.checker; text = checker.read_text(); token = "VISUAL_SOURCE = '835ec33f29b1fbd5c0b02103f1ed787b4b90d00af9a51261025c7b6df93907fb'"
        self.assertIn(token, text); pin = hashlib.sha256(json.dumps(self.fixture_source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(text.replace(token, "VISUAL_SOURCE = '" + pin + "'", 1)); self.git('add', self.checker, self.test); self.git('commit', '-qm', 'synthetic visual checker')
        self.head = self.git('rev-parse', 'HEAD').strip(); self.record_path = Path(self.tmp.name) / 'synthetic.json'
        invocation = Path('/home/german/.fabian/website-drafts/enrollment-hero-a8d8f80/checker-invocation-6904377.private.txt')
        argv = shlex.split(invocation.read_text().splitlines()[1]); self.previous = argv[argv.index('--letter-dates-preview-approval-file'):]
        self.assertEqual(len(self.previous), 76)

    def record(self):
        return {'version':1, 'purpose':'combined-visual-preview', 'sandbox_id':'home-hearings-resources', 'source':self.fixture_source, 'checkout':str(self.repo.resolve()), 'base_commit':self.base, 'hosted_commit':self.hosted, 'candidate_commit':self.candidate, 'candidate_tree':self.tree, 'head_commit':self.git('rev-parse','HEAD').strip(), 'previous_record_sha256':self.prior_digest, 'files':[{'path':n,'sha256':hashlib.sha256((self.repo/n).read_bytes()).hexdigest()} for n in self.paths+[self.checker,self.test]]}

    def write_record(self, record=None, mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(mode)
        return hashlib.sha256(self.record_path.read_bytes()).hexdigest()

    def loader(self, digest):
        code='from scripts.sandbox_check import load_visual_preview; import sys; load_visual_preview(sys.argv[1],sys.argv[2],"origin/main",None)'
        return subprocess.run([sys.executable,'-c',code,str(self.record_path),digest],cwd=self.repo,env=self.env,capture_output=True,text=True)

    def check(self, digest=None):
        args=[sys.executable,self.checker,'--base','origin/main',*self.previous]
        if digest is not None: args += ['--visual-preview-approval-file',str(self.record_path),'--visual-preview-review-sha256',digest]
        return subprocess.run(args,cwd=self.repo,env=self.env,capture_output=True,text=True)

    def test_full_checker_and_missing_authorization(self):
        result=self.check(self.write_record()); self.assertEqual(result.returncode,0,result.stdout+result.stderr); self.assertIn('BLOCKING (0)',result.stdout)
        result=self.check(); self.assertNotEqual(result.returncode,0); self.assertIn('requires its separate exact preview record',result.stdout)
        self.previous=self.previous[:-4]; result=self.check(self.write_record()); self.assertNotEqual(result.returncode,0)
        self.assertIn('Enrollment hero content requires its separate exact preview record',result.stdout)

    def test_bad_records_and_changed_historical_records(self):
        self.write_record(); self.assertNotEqual(self.loader('0'*64).returncode,0)
        for key,value in [('source',{}),('base_commit','0'*40),('hosted_commit','0'*40),('candidate_tree','0'*40),('head_commit','0'*40),('previous_record_sha256','0'*64),('files',[])]:
            r=self.record();r[key]=value;self.assertNotEqual(self.loader(self.write_record(r)).returncode,0,key)
        result=self.loader(self.write_record(mode=0o644));self.assertNotEqual(result.returncode,0);self.assertIn('mode 0600',result.stderr)
        original=list(self.previous); copy=Path(self.tmp.name)/'bad-history.json'
        for index in (1,65,69,73):
            self.previous=list(original);copy.write_bytes(Path(original[index]).read_bytes()+b' ');copy.chmod(0o600)
            self.previous[index]=str(copy);self.previous[index+2]=hashlib.sha256(copy.read_bytes()).hexdigest()
            result=self.check(self.write_record());self.assertNotEqual(result.returncode,0,index);self.assertIn('historical',result.stdout)

    def test_untracked_ignored_hidden_index_and_stat_cache(self):
        digest=self.write_record();exclude=Path(self.tmp.name)/'exclude';exclude.write_text('ignored-fixture\n');self.git('config','core.excludesFile',str(exclude))
        for name in ('untracked-fixture','ignored-fixture'):
            path=self.repo/name;path.write_text('x');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('clean checkout',result.stderr);path.unlink()
        for flag,undo in (('--assume-unchanged','--no-assume-unchanged'),('--skip-worktree','--no-skip-worktree')):
            self.git('update-index',flag,'data/news.json');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('hidden index flags',result.stderr);self.git('update-index',undo,'data/news.json')
        path=self.repo/'README.md';self.git('config','core.trustctime','false');self.git('config','core.checkStat','minimal')
        os.utime(path,ns=(1600000000000000000,1600000000000000000));self.git('update-index','--refresh','--','README.md')
        old=path.read_bytes();st=path.stat();path.write_bytes(bytes([old[0]^1])+old[1:]);os.utime(path,ns=(st.st_atime_ns,st.st_mtime_ns))
        self.assertEqual(self.git('status','--porcelain=v1'),'');result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('tracked working bytes differ',result.stderr)

    def test_unrelated_video_mode_symlink_and_extra_parent(self):
        path=self.repo/'assets/img/kids-overlooked/FABE_Overlooked_Reel_Dewey_TWI_Spicuzza.mp4'
        for kind in ('video','mode','symlink'):
            if kind=='video':path.write_bytes(path.read_bytes()+b'x')
            elif kind=='mode':path.chmod(0o755)
            else:path.unlink();path.symlink_to('/etc/hosts')
            self.git('add',str(path.relative_to(self.repo)));self.git('commit','--amend','-qm','synthetic drift')
            result=self.loader(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('six-path inventory mismatch',result.stderr);self.git('reset','--hard',self.head)
        tree=self.git('rev-parse','HEAD^{tree}').strip();second=self.git('commit-tree',tree,'-p',self.candidate,'-m','synthetic second').strip()
        merge=self.git('commit-tree',tree,'-p',self.candidate,'-p',second,'-m','synthetic merge').strip();self.git('reset','--hard',merge)
        result=self.loader(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('sole parents',result.stderr)

    def test_record_symlink_and_generic_html_css_guards(self):
        digest=self.write_record();link=Path(self.tmp.name)/'link';link.symlink_to(self.record_path.parent,target_is_directory=True);real=self.record_path;self.record_path=link/real.name
        result=self.loader(digest);self.assertNotEqual(result.returncode,0);self.assertIn('without symlinks',result.stderr);self.record_path=real
        checker=self.repo/self.checker;text=checker.read_text();marker='WARN_PATTERNS = ['
        self.assertIn(marker,text);checker.write_text(text.replace(marker,'UNSAFE.append((re.compile(r"Yes, enrollment is down", re.I), "fixture unsafe marker"))\n'+marker,1));self.git('add',self.checker);self.git('commit','--amend','-qm','synthetic unsafe probe')
        result=self.check(self.write_record());self.assertNotEqual(result.returncode,0);self.assertIn('adds fixture unsafe marker',result.stdout)
        from scripts.sandbox_check import scoped_css_problem
        self.assertIsNotNone(scoped_css_problem('body {display:none}', '.enrollment-article'))
        self.assertIsNotNone(scoped_css_problem('.enrollment-article x {background:url(https://example.invalid)}', '.enrollment-article'))
        self.assertIsNotNone(scoped_css_problem('.enrollment-article + body {display:none}', '.enrollment-article'))

if __name__ == '__main__': unittest.main()
