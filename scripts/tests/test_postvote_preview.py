"""Exact post-vote preview checks; synthetic authorization, original history read-only."""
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
CONTENT = '4318580f02d414e00cd54dece131571d722469ff'
HOSTED = 'bd464c85b8e879e8f14ea11d1868acd60b337ad4'
MAIN = '0ce0a52d7d5e2c015a6a56fb3a22da0ca30ab53c'
TREE = '18ac03d3a28efdc967a5cc189afd2bb4ea76302a'
CHECKER = 'scripts/sandbox_check.py'
TEST = 'scripts/tests/test_postvote_preview.py'


class PostVotePreviewTests(unittest.TestCase):
    def test_bridge_requires_private_attestation(self):
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            sandbox_check.load_postvote_preview(None, None, 'origin/main', None)

    def test_generic_template_safety_remains_active(self):
        for markup in ('<script>fetch("https://invalid.example")</script>',
                       '<img src=x onerror=alert(1)>',
                       '<iframe src="https://invalid.example"></iframe>'):
            self.assertTrue(sandbox_check.template_hazards(markup), markup)


class PostVoteFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='postvote-synthetic-', dir=os.environ.get('TMPDIR'))
        cls.repo = Path(cls.tmp.name) / 'repo'
        cls.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0',
                       GIT_AUTHOR_NAME='Synthetic Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid',
                       GIT_COMMITTER_NAME='Synthetic Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(cls.repo)],
                       check=True, env=cls.env, capture_output=True)
        cls.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        cls.git('fetch', '-q', '--no-tags', 'origin', 'main:refs/remotes/origin/main')
        cls.git('checkout', '-q', '--detach', CONTENT)
        for name in (CHECKER, TEST):
            shutil.copyfile(ROOT / name, cls.repo / name)
        cls.source = {'authorization': 'synthetic-only'}
        pin = hashlib.sha256(json.dumps(cls.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker = cls.repo / CHECKER
        text = checker.read_text()
        old = "POSTVOTE_SOURCE = '" + sandbox_check.POSTVOTE_SOURCE + "'"
        assert text.count(old) == 1
        checker.write_text(text.replace(old, "POSTVOTE_SOURCE = '" + pin + "'"))
        cls.git('add', CHECKER, TEST)
        cls.git('commit', '-qm', 'synthetic preview checker')
        cls.head = cls.git('rev-parse', 'HEAD').strip()
        invocation = Path('/home/german/.fabian/website-drafts/home-thumbnail-preview-d14c664/checker-invocation-bd464c8.private.txt')
        args = shlex.split(invocation.read_text().splitlines()[1])
        cls.original_args = args[args.index('--letter-dates-preview-approval-file'):]
        cls.prior = [(args[i + 1], args[i + 3]) for i in range(len(args) - 3)
                     if args[i].endswith('-approval-file') and args[i + 2].endswith('-review-sha256')]
        assert len(cls.prior) == 24
        cls.record_path = Path(cls.tmp.name) / 'synthetic-record.json'

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def git(cls, *args):
        return subprocess.run(['git', '-C', str(cls.repo), *args], env=cls.env,
                              check=True, capture_output=True, text=True).stdout

    def record(self):
        files = list(sandbox_check.POSTVOTE_CONTENT_HASHES) + [CHECKER, TEST]
        return {'version': 1, 'purpose': 'postvote-home-preview', 'sandbox_id': 'home-hearings-resources',
                'source': self.source, 'checkout': str(self.repo.resolve()), 'base_commit': MAIN,
                'hosted_commit': HOSTED, 'candidate_commit': CONTENT, 'candidate_tree': TREE,
                'head_commit': self.git('rev-parse', 'HEAD').strip(),
                'previous_record_sha256': sandbox_check.POSTVOTE_PREVIOUS[-1],
                'previous_records': [{'path': p, 'sha256': d} for p, d in self.prior],
                'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()}
                          for p in files]}

    def save(self, record=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record))
        self.record_path.chmod(0o600)
        return hashlib.sha256(self.record_path.read_bytes()).hexdigest()

    def loader(self, digest, prior=None, remote_override=None):
        code = ('from scripts.sandbox_check import load_postvote_preview;import json,sys;'
                'load_postvote_preview(sys.argv[1],sys.argv[2],"origin/main",None,json.loads(sys.argv[3]))')
        if remote_override:
            code = ('import subprocess;old=subprocess.run;'
                    'subprocess.run=lambda a,*x,**k: subprocess.CompletedProcess(a,0,stdout=sys.argv[4],stderr="") '
                    'if isinstance(a,list) and "ls-remote" in a else old(a,*x,**k);' + code)
            code = 'import sys;' + code
        return subprocess.run([sys.executable, '-c', code, str(self.record_path), digest,
                               json.dumps(self.prior if prior is None else prior), remote_override or ''],
                              cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_full_checker_requires_25th_record(self):
        args = [sys.executable, CHECKER, '--base', 'origin/main', *self.original_args]
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('requires its separate exact preview record', result.stdout)
        self.assertNotIn('POST-VOTE HOME PREVIEW ONLY', result.stdout)

    def test_full_checker_with_all_original_records(self):
        digest = self.save()
        args = [sys.executable, CHECKER, '--base', 'origin/main', '--url',
                'https://forabrighterevanston.org/sandbox/home-hearings-resources/', *self.original_args,
                '--postvote-preview-approval-file', str(self.record_path),
                '--postvote-preview-review-sha256', digest]
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('BLOCKING (0)', result.stdout)
        self.assertIn('POST-VOTE HOME PREVIEW ONLY', result.stdout)

    def test_valid_bridge_and_private_record_failures(self):
        digest = self.save()
        ok = self.loader(digest)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertNotEqual(self.loader('0' * 64).returncode, 0)
        for key, value in [('base_commit', '0' * 40), ('hosted_commit', '0' * 40),
                           ('candidate_tree', '0' * 40), ('head_commit', '0' * 40),
                           ('previous_record_sha256', '0' * 64), ('files', [])]:
            with self.subTest(key=key):
                rec = self.record(); rec[key] = value
                self.assertNotEqual(self.loader(self.save(rec)).returncode, 0)
        digest = self.save(); self.record_path.chmod(0o644)
        self.assertNotEqual(self.loader(digest).returncode, 0)
        self.record_path.chmod(0o600)
        link = Path(self.tmp.name) / 'record-symlink'
        link.symlink_to(self.record_path.parent, target_is_directory=True)
        real = self.record_path
        self.record_path = link / real.name
        self.assertNotEqual(self.loader(digest).returncode, 0)
        self.record_path = real
        altered = Path(self.tmp.name) / 'altered-old.json'
        altered.write_bytes(Path(self.prior[0][0]).read_bytes() + b' '); altered.chmod(0o600)
        prior = list(self.prior); prior[0] = (str(altered), self.prior[0][1])
        rec = self.record(); rec['previous_records'] = [{'path': p, 'sha256': d} for p, d in prior]
        self.assertNotEqual(self.loader(self.save(rec), prior).returncode, 0)
        old_path = Path(self.prior[0][0])
        old_link = Path(self.tmp.name) / 'old-record-symlink'
        old_link.symlink_to(old_path.parent, target_is_directory=True)
        prior = list(self.prior); prior[0] = (str(old_link / old_path.name), self.prior[0][1])
        rec = self.record(); rec['previous_records'] = [{'path': p, 'sha256': d} for p, d in prior]
        self.assertIn('without symlinks', self.loader(self.save(rec), prior).stderr)
        remote = MAIN + '\trefs/heads/main\n' + ('0' * 40) + '\trefs/heads/sandbox/home-hearings-resources\n'
        self.assertIn('current remote refs changed', self.loader(self.save(), remote_override=remote).stderr)

    def test_modified_historical_blob_fails_closed(self):
        digest = self.save()
        rec = json.loads(Path(self.prior[0][0]).read_text())
        old = self.git('rev-parse', rec['head_commit'] + ':' + CHECKER).strip()
        changed = subprocess.run(['git', '-C', str(self.repo), 'hash-object', '-w', '--stdin'],
                                 input=b'synthetic altered historical blob', env=self.env,
                                 capture_output=True, check=True).stdout.decode().strip()
        self.git('replace', old, changed)
        try:
            result = self.loader(digest)
            self.assertIn('historical blob digest mismatch', result.stderr)
        finally:
            self.git('replace', '-d', old)

    def test_dirty_checkout_and_index_fail_closed(self):
        digest = self.save()
        path = self.repo / 'README.md'
        original = path.read_bytes()
        path.write_bytes(original + b'\nstaged synthetic change\n')
        self.git('add', 'README.md')
        try:
            self.assertNotEqual(self.loader(digest).returncode, 0)
        finally:
            self.git('reset', '-q', 'HEAD', '--', 'README.md'); path.write_bytes(original)
        saved = path.read_bytes(); path.unlink(); path.symlink_to('/etc/hosts')
        try:
            self.assertNotEqual(self.loader(digest).returncode, 0)
        finally:
            path.unlink(); path.write_bytes(saved)
        self.git('config', 'core.excludesFile', str(Path(self.tmp.name) / 'exclude'))
        (Path(self.tmp.name) / 'exclude').write_text('ignored-fixture\n')
        for name in ('untracked-fixture', 'ignored-fixture'):
            with self.subTest(name=name):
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
        path = self.repo / 'README.md'
        self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', 'README.md')
        original = path.read_bytes(); st = path.stat()
        try:
            path.write_bytes(bytes([original[0] ^ 1]) + original[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
            self.assertEqual(self.git('status', '--porcelain=v1'), '')
            self.assertIn('tracked working bytes differ', self.loader(digest).stderr)
        finally:
            path.write_bytes(original); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.git('update-ref', 'refs/remotes/origin/main', HOSTED)
        try:
            self.assertIn('current origin or base mismatch', self.loader(digest).stderr)
        finally:
            self.git('update-ref', 'refs/remotes/origin/main', MAIN)

    def test_committed_unauthorized_paths_and_ancestry_fail(self):
        for name, addition in [('assets/js/letter-content.js', b'\nfetch("https://invalid.example")'),
                               ('assets/css/campaign.css', b'\nbody{background:url(https://invalid.example)}'),
                               ('_includes/pages/home.html', b'\n<script>bad()</script>')]:
            with self.subTest(path=name):
                path = self.repo / name; path.write_bytes(path.read_bytes() + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized edit')
                result = self.loader(self.save())
                self.assertIn('inventory mismatch', result.stderr)
                self.git('reset', '--hard', self.head)
        path = self.repo / 'README.md'; path.chmod(0o755)
        self.git('add', 'README.md'); self.git('commit', '--amend', '-qm', 'synthetic mode change')
        self.assertIn('inventory mismatch', self.loader(self.save()).stderr)
        self.git('reset', '--hard', self.head)
        self.git('commit', '--allow-empty', '-qm', 'synthetic extra parent step')
        self.assertIn('sole-parent ancestry', self.loader(self.save()).stderr)
        self.git('reset', '--hard', self.head)


if __name__ == '__main__':
    unittest.main()
