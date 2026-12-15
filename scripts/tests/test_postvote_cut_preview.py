"""Synthetic cut authorization with genuine, immutable historical records."""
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
CONTENT = '1831ca38a194069b0da9da7b3c8d13efc983de31'
HOSTED = '5de4fed0da16344859d8062f12b2363b0ccdf856'
MAIN = '0ce0a52d7d5e2c015a6a56fb3a22da0ca30ab53c'
TREE = 'fc43c4d189826993eac652fc9cfcd316b75553be'
CHECKER = 'scripts/sandbox_check.py'
TEST = 'scripts/tests/test_postvote_cut_preview.py'
URL = 'https://forabrighterevanston.org/sandbox/home-hearings-resources/'


class CutPreviewTests(unittest.TestCase):
    def test_private_26th_record_required(self):
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            sandbox_check.load_postvote_cut_preview(None, None, 'origin/main', None, None, None, None)

    def test_generic_markup_hazards_remain_active(self):
        for markup in ('<script>fetch("https://invalid.example")</script>',
                       '<img src=x onerror=alert(1)>',
                       '<iframe src="https://invalid.example"></iframe>'):
            self.assertTrue(sandbox_check.template_hazards(markup))


class CutFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='cut-synthetic-', dir=os.environ.get('TMPDIR'))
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
        cls.image = Path(cls.tmp.name) / 'synthetic.png'
        cls.image.write_bytes(b'synthetic private image'); cls.image.chmod(0o600)
        cls.source = {'authorization': 'synthetic-only', 'screenshot': {'path': str(cls.image),
                      'bytes': cls.image.stat().st_size, 'sha256': hashlib.sha256(cls.image.read_bytes()).hexdigest()}}
        pin = hashlib.sha256(json.dumps(cls.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker = cls.repo / CHECKER
        text = checker.read_text()
        old = "CUT_SOURCE = '" + sandbox_check.CUT_SOURCE + "'"
        assert text.count(old) == 1
        checker.write_text(text.replace(old, "CUT_SOURCE = '" + pin + "'"))
        cls.git('add', CHECKER, TEST); cls.git('commit', '-qm', 'synthetic cut checker')
        cls.head = cls.git('rev-parse', 'HEAD').strip()
        invocation = Path('/home/german/.fabian/website-drafts/post-vote-preview-4318580/final-check-command.private.txt')
        args = shlex.split(invocation.read_text().splitlines()[1])
        cls.original_args = args[args.index('--letter-dates-preview-approval-file'):]
        records = [(args[i + 1], args[i + 3]) for i in range(len(args) - 3)
                   if args[i].endswith('-approval-file') and args[i + 2].endswith('-review-sha256')]
        assert len(records) == 25
        cls.prior, (cls.previous_file, cls.previous_digest) = records[:24], records[24]
        cls.record_path = Path(cls.tmp.name) / 'synthetic-record.json'

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def git(cls, *args):
        return subprocess.run(['git', '-C', str(cls.repo), *args], env=cls.env,
                              check=True, capture_output=True, text=True).stdout

    def record(self):
        files = [sandbox_check.CUT_HOME, CHECKER, TEST]
        entries = [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in files]
        statuses = [dict(entries[0], status='M', mode='100644')]
        maintenance = [dict(entries[1], status='M', mode='100644'), dict(entries[2], status='A', mode='100644')]
        return {'version': 1, 'purpose': 'postvote-background-cut-preview', 'sandbox_id': 'home-hearings-resources',
                'source': self.source, 'checkout': str(self.repo.resolve()), 'base_commit': MAIN,
                'hosted_commit': HOSTED, 'candidate_commit': CONTENT, 'candidate_tree': TREE,
                'head_commit': self.git('rev-parse', 'HEAD').strip(), 'head_tree': self.git('rev-parse', 'HEAD^{tree}').strip(),
                'previous_record_sha256': self.previous_digest, 'content_changes': statuses, 'maintenance_changes': maintenance,
                'previous_records': [{'path': p, 'sha256': d} for p, d in self.prior + [(self.previous_file, self.previous_digest)]],
                'files': entries}

    def save(self, record=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record))
        self.record_path.chmod(0o600)
        return hashlib.sha256(self.record_path.read_bytes()).hexdigest()

    def loader(self, digest, prior=None, previous_file=None, previous_digest=None, remote_override=None, candidate_override=None):
        code = ('from scripts.sandbox_check import load_postvote_cut_preview;import json,sys;'
                'load_postvote_cut_preview(sys.argv[1],sys.argv[2],"origin/main",sys.argv[3],sys.argv[4],sys.argv[5],json.loads(sys.argv[6]))')
        if remote_override:
            code = ('import sys,subprocess;old=subprocess.run;'
                    'subprocess.run=lambda a,*x,**k: subprocess.CompletedProcess(a,0,stdout=sys.argv[7],stderr="") '
                    'if isinstance(a,list) and "ls-remote" in a else old(a,*x,**k);' + code)
        if candidate_override:
            code = 'import sys,scripts.sandbox_check as sc;sc.CUT_CONTENT=sys.argv[8];sc.CUT_TREE=sys.argv[9];' + code
        candidate = candidate_override or ('', '')
        return subprocess.run([sys.executable, '-c', code, str(self.record_path), digest, URL,
                               previous_file or self.previous_file, previous_digest or self.previous_digest,
                               json.dumps(self.prior if prior is None else prior), remote_override or '', *candidate],
                              cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_full_checker_requires_26th(self):
        args = [sys.executable, CHECKER, '--base', 'origin/main', '--url', URL, *self.original_args]
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('requires its separate exact preview record', result.stdout)
        self.assertNotIn('BACKGROUND CUT PREVIEW ONLY', result.stdout)

    def test_full_checker_with_all_26(self):
        digest = self.save()
        args = [sys.executable, CHECKER, '--base', 'origin/main', '--url', URL, *self.original_args,
                '--postvote-cut-preview-approval-file', str(self.record_path),
                '--postvote-cut-preview-review-sha256', digest]
        result = subprocess.run(args, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=150)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('BLOCKING (0)', result.stdout)
        self.assertIn('BACKGROUND CUT PREVIEW ONLY', result.stdout)

    def test_record_provenance_and_remote_rejections(self):
        digest = self.save()
        ok = self.loader(digest)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertNotEqual(self.loader('0' * 64).returncode, 0)
        for key, value in [('base_commit', '0' * 40), ('hosted_commit', '0' * 40),
                           ('candidate_tree', '0' * 40), ('head_commit', '0' * 40), ('head_tree', '0' * 40),
                           ('previous_record_sha256', '0' * 64), ('files', []), ('content_changes', []), ('maintenance_changes', [])]:
            with self.subTest(key=key):
                rec = self.record(); rec[key] = value
                self.assertNotEqual(self.loader(self.save(rec)).returncode, 0)
        digest = self.save(); self.record_path.chmod(0o644)
        self.assertNotEqual(self.loader(digest).returncode, 0); self.record_path.chmod(0o600)
        link = Path(self.tmp.name) / 'record-symlink'; link.symlink_to(self.record_path.parent, target_is_directory=True)
        real = self.record_path; self.record_path = link / real.name
        self.assertNotEqual(self.loader(digest).returncode, 0); self.record_path = real
        bad = Path(self.tmp.name) / 'altered-previous.json'
        bad.write_bytes(Path(self.previous_file).read_bytes() + b' '); bad.chmod(0o600)
        rec = self.record(); rec['previous_records'][-1]['path'] = str(bad)
        self.assertNotEqual(self.loader(self.save(rec), previous_file=str(bad)).returncode, 0)
        old_path = Path(self.prior[0][0]); old_link = Path(self.tmp.name) / 'old-symlink'
        old_link.symlink_to(old_path.parent, target_is_directory=True)
        prior = list(self.prior); prior[0] = (str(old_link / old_path.name), self.prior[0][1])
        rec = self.record(); rec['previous_records'] = [{'path': p, 'sha256': d} for p, d in prior + [(self.previous_file, self.previous_digest)]]
        self.assertIn('prior record paths or digests mismatch', self.loader(self.save(rec), prior=prior).stderr)
        previous_path = Path(self.previous_file)
        previous_link = Path(self.tmp.name) / 'previous-symlink'
        previous_link.symlink_to(previous_path.parent, target_is_directory=True)
        previous_alias = str(previous_link / previous_path.name)
        rec = self.record(); rec['previous_records'][-1]['path'] = previous_alias
        self.assertIn('without symlinks', self.loader(self.save(rec), previous_file=previous_alias).stderr)
        remote = MAIN + '\trefs/heads/main\n' + ('0' * 40) + '\trefs/heads/sandbox/home-hearings-resources\n'
        self.assertIn('current remote refs changed', self.loader(self.save(), remote_override=remote).stderr)
        original = self.image.read_bytes(); self.image.write_bytes(b'x' * len(original))
        try:
            self.assertIn('screenshot private evidence mismatch', self.loader(self.save()).stderr)
        finally:
            self.image.write_bytes(original)

    def test_historical_blob_corruption_rejected(self):
        digest = self.save()
        rec = json.loads(Path(self.prior[0][0]).read_text())
        old = self.git('rev-parse', rec['head_commit'] + ':' + CHECKER).strip()
        changed = subprocess.run(['git', '-C', str(self.repo), 'hash-object', '-w', '--stdin'],
                                 input=b'synthetic altered historical blob', env=self.env,
                                 capture_output=True, check=True).stdout.decode().strip()
        self.git('replace', old, changed)
        try:
            self.assertIn('historical blob digest mismatch', self.loader(digest).stderr)
        finally:
            self.git('replace', '-d', old)

    def test_dirty_index_ignored_untracked_symlinks_and_stat_cache(self):
        digest = self.save()
        path = self.repo / 'README.md'; original = path.read_bytes()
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
        self.git('config', 'core.excludesFile', str(Path(self.tmp.name) / 'exclude'))
        (Path(self.tmp.name) / 'exclude').write_text('ignored-fixture\n')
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

    def test_content_commit_with_extra_markup_fails_pure_deletion(self):
        checker = (self.repo / CHECKER).read_bytes(); test = (self.repo / TEST).read_bytes()
        self.git('checkout', '-q', '--detach', HOSTED)
        try:
            path = self.repo / sandbox_check.CUT_HOME
            old = path.read_bytes()
            marker = b'<section class="cx-section--navy" aria-labelledby="home-action-title">\n'
            start = old.index(marker); end = old.index(b'</section>\n\n', start) + len(b'</section>\n\n')
            path.write_bytes(old[:start] + old[end:] + b'\n<script>bad()</script>\n')
            self.git('add', sandbox_check.CUT_HOME); self.git('commit', '-qm', 'synthetic bad content')
            fake_content = self.git('rev-parse', 'HEAD').strip(); fake_tree = self.git('rev-parse', 'HEAD^{tree}').strip()
            (self.repo / CHECKER).write_bytes(checker); (self.repo / TEST).write_bytes(test)
            self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic checker child')
            rec = self.record(); rec['candidate_commit'] = fake_content; rec['candidate_tree'] = fake_tree
            result = self.loader(self.save(rec), candidate_override=(fake_content, fake_tree))
            self.assertIn('exact approved pure deletion', result.stderr)
        finally:
            self.git('checkout', '-q', '--detach', self.head)

    def test_unauthorized_committed_paths_mode_and_ancestry(self):
        for name, addition in [('assets/js/letter-content.js', b'\nfetch("https://invalid.example")'),
                               ('assets/css/campaign.css', b'\nbody{background:url(https://invalid.example)}'),
                               (sandbox_check.CUT_HOME, b'\n<script>bad()</script>')]:
            with self.subTest(path=name):
                path = self.repo / name; path.write_bytes(path.read_bytes() + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized edit')
                self.assertIn('inventory mismatch', self.loader(self.save()).stderr)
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
