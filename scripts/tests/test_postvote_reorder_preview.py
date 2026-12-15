"""Synthetic reorder authorization with genuine, immutable historical records."""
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

from scripts import sandbox_check

ROOT = Path(__file__).resolve().parents[2]
CONTENT = '598ea77a46d4c80aa2e9959c9899427a50446caa'
HOSTED = 'd9ed54f4f1c01dbd6fb1eb852181eb9878b952c7'
MAIN = '0ce0a52d7d5e2c015a6a56fb3a22da0ca30ab53c'
TREE = 'f7887f2f0a006bcc50a027c122e01611993ed8b1'
CHECKER = 'scripts/sandbox_check.py'
TEST = 'scripts/tests/test_postvote_reorder_preview.py'
URL = 'https://forabrighterevanston.org/sandbox/home-hearings-resources/'


class ReorderPreviewTests(unittest.TestCase):
    def test_independent_record_required(self):
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            sandbox_check.load_postvote_reorder_preview(None, None, 'origin/main', None, None, None, None, None, None)

    def test_generic_markup_hazards_remain_active(self):
        for markup in ('<script>fetch("https://invalid.example")</script>', '<img src=x onerror=alert(1)>', '<iframe src="https://invalid.example"></iframe>'):
            self.assertTrue(sandbox_check.template_hazards(markup))


class ReorderFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='reorder-synthetic-', dir=os.environ.get('TMPDIR'))
        cls.repo = Path(cls.tmp.name) / 'repo'
        cls.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0',
                       GIT_AUTHOR_NAME='Synthetic Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
                       GIT_COMMITTER_NAME='Synthetic Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(cls.repo)], check=True, env=cls.env, capture_output=True)
        cls.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        cls.git('fetch', '-q', '--no-tags', 'origin', 'main:refs/remotes/origin/main')
        cls.git('checkout', '-q', '--detach', CONTENT)
        for name in (CHECKER, TEST):
            shutil.copyfile(ROOT / name, cls.repo / name)
        cls.source = {'authorization': 'synthetic-only'}
        pin = hashlib.sha256(json.dumps(cls.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker = cls.repo / CHECKER; text = checker.read_text()
        old = "REORDER_SOURCE = '" + sandbox_check.REORDER_SOURCE + "'"; assert text.count(old) == 1
        checker.write_text(text.replace(old, "REORDER_SOURCE = '" + pin + "'"))
        cls.git('add', CHECKER, TEST); cls.git('commit', '-qm', 'synthetic reorder checker')
        cls.head = cls.git('rev-parse', 'HEAD').strip()
        invocation = Path('/home/german/.fabian/website-drafts/post-vote-cut-background-1831ca3/checker-command-d9ed54f.private.txt')
        args = shlex.split(invocation.read_text().splitlines()[1]); cls.original_args = args[args.index('--letter-dates-preview-approval-file'):]
        records = [(args[i + 1], args[i + 3]) for i in range(len(args) - 3) if args[i].endswith('-approval-file') and args[i + 2].endswith('-review-sha256')]
        assert len(records) == 26
        cls.prior, (cls.post_file, cls.post_digest), (cls.cut_file, cls.cut_digest) = records[:24], records[24], records[25]
        cls.record_path = Path(cls.tmp.name) / 'synthetic-record.json'

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def git(cls, *args):
        return subprocess.run(['git', '-C', str(cls.repo), *args], env=cls.env, check=True, capture_output=True, text=True).stdout

    def record(self):
        paths = [sandbox_check.CUT_HOME, CHECKER, TEST]
        files = [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]
        return {'version': 1, 'purpose': 'postvote-signup-reorder-preview', 'sandbox_id': 'home-hearings-resources',
                'source': self.source, 'checkout': str(self.repo.resolve()), 'base_commit': MAIN,
                'hosted_commit': HOSTED, 'candidate_commit': CONTENT, 'candidate_tree': TREE,
                'head_commit': self.git('rev-parse', 'HEAD').strip(), 'head_tree': self.git('rev-parse', 'HEAD^{tree}').strip(),
                'previous_record_sha256': self.cut_digest,
                'previous_records': [{'path': p, 'sha256': d} for p, d in self.prior + [(self.post_file, self.post_digest), (self.cut_file, self.cut_digest)]],
                'content_changes': [dict(files[0], status='M', mode='100644')],
                'maintenance_changes': [dict(files[1], status='M', mode='100644'), dict(files[2], status='A', mode='100644')], 'files': files}

    def save(self, record=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        return hashlib.sha256(self.record_path.read_bytes()).hexdigest()

    def loader(self, digest, prior=None, cut_file=None, remote_override=None, candidate_override=None):
        code = ('from scripts.sandbox_check import load_postvote_reorder_preview;import json,sys;'
                'load_postvote_reorder_preview(sys.argv[1],sys.argv[2],"origin/main",sys.argv[3],sys.argv[4],sys.argv[5],sys.argv[6],sys.argv[7],json.loads(sys.argv[8]))')
        if remote_override:
            code = ('import sys,subprocess;old=subprocess.run;'
                    'subprocess.run=lambda a,*x,**k: subprocess.CompletedProcess(a,0,stdout=sys.argv[9],stderr="") '
                    'if isinstance(a,list) and "ls-remote" in a else old(a,*x,**k);' + code)
        if candidate_override:
            code = 'import sys,scripts.sandbox_check as sc;sc.REORDER_CONTENT=sys.argv[10];sc.REORDER_TREE=sys.argv[11];' + code
        candidate = candidate_override or ('', '')
        return subprocess.run([sys.executable, '-c', code, str(self.record_path), digest, URL,
                               cut_file or self.cut_file, self.cut_digest, self.post_file, self.post_digest,
                               json.dumps(self.prior if prior is None else prior), remote_override or '', *candidate],
                              cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_full_checker_requires_27th(self):
        args = [sys.executable, CHECKER, '--base', 'origin/main', '--url', URL, *self.original_args]
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=150)
        self.assertNotEqual(result.returncode, 0); self.assertIn('requires its separate exact preview record', result.stdout)
        self.assertNotIn('SIGNUP REORDER PREVIEW ONLY', result.stdout)

    def test_full_checker_with_all_27(self):
        digest = self.save()
        args = [sys.executable, CHECKER, '--base', 'origin/main', '--url', URL, *self.original_args,
                '--postvote-reorder-preview-approval-file', str(self.record_path), '--postvote-reorder-preview-review-sha256', digest]
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=170)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('BLOCKING (0)', result.stdout); self.assertIn('SIGNUP REORDER PREVIEW ONLY', result.stdout)

    def test_record_provenance_remote_and_symlink_rejections(self):
        digest = self.save(); ok = self.loader(digest); self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertNotEqual(self.loader('0' * 64).returncode, 0)
        for key, value in [('base_commit', '0' * 40), ('hosted_commit', '0' * 40), ('candidate_tree', '0' * 40),
                           ('head_commit', '0' * 40), ('head_tree', '0' * 40), ('previous_record_sha256', '0' * 64),
                           ('files', []), ('content_changes', []), ('maintenance_changes', [])]:
            with self.subTest(key=key):
                rec = self.record(); rec[key] = value; self.assertNotEqual(self.loader(self.save(rec)).returncode, 0)
        digest = self.save(); self.record_path.chmod(0o644)
        self.assertNotEqual(self.loader(digest).returncode, 0); self.record_path.chmod(0o600)
        link = Path(self.tmp.name) / 'record-symlink'; link.symlink_to(self.record_path.parent, target_is_directory=True)
        real = self.record_path; self.record_path = link / real.name
        self.assertNotEqual(self.loader(digest).returncode, 0); self.record_path = real
        bad = Path(self.tmp.name) / 'altered-previous.json'; bad.write_bytes(Path(self.cut_file).read_bytes() + b' '); bad.chmod(0o600)
        rec = self.record(); rec['previous_records'][-1]['path'] = str(bad)
        self.assertNotEqual(self.loader(self.save(rec), cut_file=str(bad)).returncode, 0)
        old = Path(self.cut_file); alias = Path(self.tmp.name) / 'prior-symlink'; alias.symlink_to(old.parent, target_is_directory=True)
        rec = self.record(); rec['previous_records'][-1]['path'] = str(alias / old.name)
        self.assertIn('without symlinks', self.loader(self.save(rec), cut_file=str(alias / old.name)).stderr)
        remote = MAIN + '\trefs/heads/main\n' + ('0' * 40) + '\trefs/heads/sandbox/home-hearings-resources\n'
        self.assertIn('current remote refs changed', self.loader(self.save(), remote_override=remote).stderr)

    def test_historical_blob_corruption_rejected(self):
        digest = self.save(); rec = json.loads(Path(self.prior[0][0]).read_text())
        old = self.git('rev-parse', rec['head_commit'] + ':' + CHECKER).strip()
        changed = subprocess.run(['git', '-C', str(self.repo), 'hash-object', '-w', '--stdin'], input=b'synthetic altered historical blob', env=self.env, capture_output=True, check=True).stdout.decode().strip()
        self.git('replace', old, changed)
        try:
            self.assertIn('historical blob digest mismatch', self.loader(digest).stderr)
        finally:
            self.git('replace', '-d', old)

    def test_dirty_index_ignored_untracked_symlink_and_stat_cache(self):
        digest = self.save(); path = self.repo / 'README.md'; original = path.read_bytes()
        path.write_bytes(original + b'\nstaged synthetic change\n'); self.git('add', 'README.md')
        try:
            self.assertNotEqual(self.loader(digest).returncode, 0)
        finally:
            self.git('reset', '-q', 'HEAD', '--', 'README.md'); path.write_bytes(original)
        path.unlink(); path.symlink_to('/etc/hosts')
        try:
            self.assertNotEqual(self.loader(digest).returncode, 0)
        finally:
            path.unlink(); path.write_bytes(original)
        self.git('config', 'core.excludesFile', str(Path(self.tmp.name) / 'exclude')); (Path(self.tmp.name) / 'exclude').write_text('ignored-fixture\n')
        for name in ('untracked-fixture', 'ignored-fixture'):
            path = self.repo / name; path.write_text('x')
            try:
                self.assertIn('clean checkout', self.loader(digest).stderr)
            finally:
                path.unlink()
        for flag, undo in (('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')):
            self.git('update-index', flag, 'data/news.json')
            try:
                self.assertIn('hidden index flags', self.loader(digest).stderr)
            finally:
                self.git('update-index', undo, 'data/news.json')
        path = self.repo / 'README.md'; self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', 'README.md')
        original = path.read_bytes(); st = path.stat()
        try:
            path.write_bytes(bytes([original[0] ^ 1]) + original[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertEqual(self.git('status', '--porcelain=v1'), ''); self.assertIn('tracked working bytes differ', self.loader(digest).stderr)
        finally:
            path.write_bytes(original); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.git('update-ref', 'refs/remotes/origin/main', HOSTED)
        try:
            self.assertIn('current origin or base mismatch', self.loader(digest).stderr)
        finally:
            self.git('update-ref', 'refs/remotes/origin/main', MAIN)

    def test_changed_signup_destination_fails_exact_move(self):
        checker = (self.repo / CHECKER).read_bytes(); test = (self.repo / TEST).read_bytes()
        self.git('checkout', '-q', '--detach', HOSTED)
        try:
            path = self.repo / sandbox_check.CUT_HOME; old = path.read_bytes()
            s = old.index(b'      <div class="cx-btns cx-btns--flush">\n'); e = old.index(b'      <h1 class="cx-h2" id="hero-title">', s)
            p = old.index(b'      <p class="cx-hero__lead">', e); after = old.index(b'\n', p) + 1
            block = old[s:e].replace(b'data-dialog-open="updates-dialog"', b'data-dialog-open="updates-dialog" formaction="https://invalid.example"')
            path.write_bytes(old[:s] + old[e:after] + block + old[after:])
            self.git('add', sandbox_check.CUT_HOME); self.git('commit', '-qm', 'synthetic bad content')
            fake = self.git('rev-parse', 'HEAD').strip(); tree = self.git('rev-parse', 'HEAD^{tree}').strip()
            (self.repo / CHECKER).write_bytes(checker); (self.repo / TEST).write_bytes(test)
            self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic checker child')
            rec = self.record(); rec['candidate_commit'] = fake; rec['candidate_tree'] = tree
            self.assertIn('exact unchanged signup block move', self.loader(self.save(rec), candidate_override=(fake, tree)).stderr)
        finally:
            self.git('checkout', '-q', '--detach', self.head)

    def test_unauthorized_paths_mode_and_ancestry(self):
        for name, addition in [('assets/js/letter-content.js', b'\nfetch("https://invalid.example")'), ('assets/css/campaign.css', b'\nbody{background:url(https://invalid.example)}'), (sandbox_check.CUT_HOME, b'\n<script>bad()</script>')]:
            with self.subTest(path=name):
                path = self.repo / name; path.write_bytes(path.read_bytes() + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized edit')
                self.assertIn('inventory mismatch', self.loader(self.save()).stderr); self.git('reset', '--hard', self.head)
        path = self.repo / 'README.md'; path.chmod(0o755); self.git('add', 'README.md'); self.git('commit', '--amend', '-qm', 'synthetic mode change')
        self.assertIn('inventory mismatch', self.loader(self.save()).stderr); self.git('reset', '--hard', self.head)
        self.git('commit', '--allow-empty', '-qm', 'synthetic extra parent step')
        self.assertIn('sole-parent ancestry', self.loader(self.save()).stderr); self.git('reset', '--hard', self.head)


if __name__ == '__main__':
    unittest.main()
