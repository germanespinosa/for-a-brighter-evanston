"""Synthetic tests for the Enrollment Dec 11 preview; no fixture authorizes a release."""
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

class EnrollmentDec11PreviewTests(unittest.TestCase):
    def test_checker_exposes_separate_revision_record(self):
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/sandbox_check.py'), '--help'],
                                capture_output=True, text=True, check=True)
        self.assertIn('--enrollment-dec11-preview-approval-file', result.stdout)
        self.assertIn('--enrollment-dec11-preview-review-sha256', result.stdout)

    def test_supplied_revision_record_is_not_ignored(self):
        result = subprocess.run([sys.executable, str(ROOT / 'scripts/sandbox_check.py'),
                                 '--enrollment-dec11-preview-approval-file', '/nonexistent-fixture',
                                 '--enrollment-dec11-preview-review-sha256', '0' * 64],
                                cwd=ROOT, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid Enrollment Dec11 preview approval', result.stdout)

    def test_revision_requires_a_hash_bound_private_record(self):
        from scripts.sandbox_check import load_enrollment_dec11_preview
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            load_enrollment_dec11_preview(None, None, 'origin/main', None)

    def test_historical_records_validate_as_historical_objects(self):
        from scripts.sandbox_check import load_kids_preview
        invocation = Path('/home/german/.fabian/website-drafts/dec14-vote-preview-eac798/original-checker-invocation.private.txt')
        args = shlex.split(invocation.read_text().splitlines()[1])
        args = args[args.index('--letter-dates-preview-approval-file'):]
        records = {args[i][2:-len('-preview-approval-file')].replace('-', '_'): (args[i+1], args[i+3]) for i in range(0, len(args), 4)}
        records['dec14'] = ('/home/german/.fabian/website-drafts/dec14-vote-preview-eac798/preview-authorization-f31c292.json', '70fc9586b1a9c2cc04f88007fd8d665dcadfffd75e8851638d832193b67bb0a0')
        names = {'headline': 'kids_headline', 'zip': 'numbers_zip', 'revision': 'numbers_revision', 'graphic': 'kids_graphic', 'enrollment': 'enrollment', 'numbers_new': 'numbers_new_revision', 'numbers_home': 'numbers_home', 'removal': 'kids_home_removal', 'mobile': 'mobile', 'refresh': 'kids_refresh', 'dec10': 'kids_dec10', 'vulnerable': 'kids_vulnerable', 'fullwidth': 'home_fullwidth', 'dec14': 'dec14'}
        kwargs = {'historical_dec14': True}
        for arg, key in names.items():
            kwargs[arg + '_file'], kwargs[arg + '_digest'] = records[key]
            kwargs['require_' + arg] = True
        result = load_kids_preview(*records['kids'], *records['numbers'], *records['letter_dates'], 'origin/main', None, **kwargs)
        self.assertIn('scripts/sandbox_check.py', result)

class FixtureGateTests(unittest.TestCase):
    """Run synthetic records in a disposable clone, with real remote refs."""
    candidate = '1c7759082bfa25072b24d7f299f63e5834af77a9'
    hosted = 'f31c292a2ab03eca8f7f55a5b2d0343962132733'
    base = '8bdf5faff5086487da29ce9ea80bdd9f24d628d1'
    tree = '40e1aea212a81828ff947b0d5366e93aa1c187e7'
    checker = 'scripts/sandbox_check.py'
    test = 'scripts/tests/test_enrollment_dec11_preview.py'
    page = 'articles/yes-enrollment-is-down/index.html'
    script = 'assets/js/enrollment-article.js'
    fixture_source = {'actor': 'FIXTURE', 'approval': 'SYNTHETIC ONLY'}

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True, capture_output=True, text=True, env=self.env).stdout

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='enrollment-dec11-fixture-', dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0', GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid', GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=self.env, capture_output=True)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('fetch', '-q', '--no-tags', 'origin', 'main:refs/remotes/origin/main')
        self.git('checkout', '-qB', 'review/enrollment-dec11-local', self.candidate)
        for name in (self.checker, self.test):
            shutil.copyfile(ROOT / name, self.repo / name)
        checker = self.repo / self.checker
        pin = hashlib.sha256(json.dumps(self.fixture_source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        original = checker.read_text()
        token = "ENROLLMENT_DEC11_SOURCE = '3437d392d7489218e670c67ca9fdb9346fe0a1a5dfa20cf4af8b7ffe1ffd5259'"
        self.assertIn(token, original)
        checker.write_text(original.replace(token, "ENROLLMENT_DEC11_SOURCE = '" + pin + "'", 1))
        self.git('add', self.checker, self.test)
        self.git('commit', '-qm', 'synthetic checker and tests')
        self.head = self.git('rev-parse', 'HEAD').strip()
        self.record_path = Path(self.tmp.name) / 'fixture.json'
        invocation = Path('/home/german/.fabian/website-drafts/dec14-vote-preview-eac798/original-checker-invocation.private.txt')
        all_args = shlex.split(invocation.read_text().splitlines()[1])
        self.previous = all_args[all_args.index('--letter-dates-preview-approval-file'):]
        self.previous += ['--dec14-vote-preview-approval-file', '/home/german/.fabian/website-drafts/dec14-vote-preview-eac798/preview-authorization-f31c292.json', '--dec14-vote-preview-review-sha256', '70fc9586b1a9c2cc04f88007fd8d665dcadfffd75e8851638d832193b67bb0a0']

    def record(self):
        names = [self.page, self.script, self.checker, self.test]
        return {'version': 1, 'purpose': 'enrollment-dec11-preview', 'sandbox_id': 'home-hearings-resources', 'source': self.fixture_source, 'checkout': str(self.repo.resolve()), 'base_commit': self.base, 'hosted_commit': self.hosted, 'candidate_commit': self.candidate, 'candidate_tree': self.tree, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': n, 'sha256': hashlib.sha256((self.repo / n).read_bytes()).hexdigest()} for n in names]}

    def write_record(self, value=None, mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if value is None else value))
        self.record_path.chmod(mode)
        return hashlib.sha256(self.record_path.read_bytes()).hexdigest()

    def loader(self, digest):
        command = 'from scripts.sandbox_check import load_enrollment_dec11_preview; import sys; load_enrollment_dec11_preview(sys.argv[1], sys.argv[2], "origin/main", None)'
        return subprocess.run([sys.executable, '-c', command, str(self.record_path), digest], cwd=self.repo, env=self.env, capture_output=True, text=True)

    def checker_run(self, digest):
        return subprocess.run([sys.executable, self.checker, '--base', 'origin/main', *self.previous, '--enrollment-dec11-preview-approval-file', str(self.record_path), '--enrollment-dec11-preview-review-sha256', digest], cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_hosted_letter_check_uses_current_hosted_parent(self):
        result = subprocess.run([sys.executable, self.checker, '--base', 'origin/main', '--url', 'https://forabrighterevanston.org/sandbox/home-hearings-resources/', *self.previous, '--enrollment-dec11-preview-approval-file', str(self.record_path), '--enrollment-dec11-preview-review-sha256', self.write_record()], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('BLOCKING (0)', result.stdout)

    def test_synthetic_record_passes_full_real_checker(self):
        result = self.checker_run(self.write_record())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('BLOCKING (0)', result.stdout)
        self.assertIn('PREVIEW ONLY', result.stdout)

    def test_fake_record_digest_schema_and_file_permissions_fail(self):
        good = self.write_record()
        self.assertNotEqual(self.loader('0' * 64).returncode, 0)
        for key, value in [('source', {}), ('base_commit', '0' * 40), ('hosted_commit', '0' * 40), ('candidate_tree', '0' * 40), ('head_commit', '0' * 40), ('files', [])]:
            rec = self.record(); rec[key] = value
            result = self.loader(self.write_record(rec))
            self.assertNotEqual(result.returncode, 0, key)
        digest = self.write_record(mode=0o644)
        result = self.loader(digest)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('mode 0600', result.stderr)
        self.assertNotEqual(good, '')

    def test_untracked_ignored_hidden_and_stat_cache_drift_fail(self):
        digest = self.write_record()
        exclude = Path(self.tmp.name) / 'exclude'; exclude.write_text('ignored-fixture\n')
        self.git('config', 'core.excludesFile', str(exclude))
        for name in ('untracked-fixture', 'ignored-fixture'):
            path = self.repo / name; path.write_text('fixture')
            result = self.loader(digest); self.assertNotEqual(result.returncode, 0); self.assertIn('clean checkout', result.stderr)
            path.unlink()
        for flag, undo in (('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')):
            self.git('update-index', flag, 'data/news.json')
            result = self.loader(digest); self.assertNotEqual(result.returncode, 0); self.assertIn('hidden index flags', result.stderr)
            self.git('update-index', undo, 'data/news.json')
        path = self.repo / 'README.md'
        self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', 'README.md')
        old = path.read_bytes(); st = path.stat(); path.write_bytes(bytes([old[0] ^ 1]) + old[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        result = self.loader(digest); self.assertNotEqual(result.returncode, 0); self.assertIn('tracked working bytes differ', result.stderr)

    def test_mode_symlink_extra_committed_path_and_second_parent_fail(self):
        path = self.repo / 'README.md'
        for kind in ('mode', 'symlink', 'content'):
            if kind == 'mode': path.chmod(0o755)
            elif kind == 'symlink': path.unlink(); path.symlink_to('/etc/hosts')
            else: path.write_bytes(path.read_bytes() + b'fixture')
            self.git('add', 'README.md'); self.git('commit', '--amend', '-qm', 'synthetic drift')
            result = self.loader(self.write_record())
            self.assertNotEqual(result.returncode, 0, kind)
            self.assertIn('four-path inventory mismatch', result.stderr)
            self.git('reset', '--hard', self.head)
        tree = self.git('rev-parse', 'HEAD^{tree}').strip()
        other = self.git('commit-tree', tree, '-p', self.candidate, '-m', 'synthetic second').strip()
        merge = self.git('commit-tree', tree, '-p', self.candidate, '-p', other, '-m', 'synthetic merge').strip()
        self.git('reset', '--hard', merge)
        result = self.loader(self.write_record())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('sole parents', result.stderr)

    def test_historical_record_must_be_original_digest(self):
        changed = Path(self.tmp.name) / 'bad-historical.json'
        changed.write_bytes(Path(self.previous[-3]).read_bytes() + b' '); changed.chmod(0o600)
        self.previous[-3] = str(changed)
        self.previous[-1] = hashlib.sha256(changed.read_bytes()).hexdigest()
        result = self.checker_run(self.write_record())
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('historical Dec14 record pin mismatch', result.stdout)

    def test_record_symlinked_parent_is_rejected(self):
        digest = self.write_record()
        link = Path(self.tmp.name) / 'link'; link.symlink_to(self.record_path.parent, target_is_directory=True)
        self.record_path = link / self.record_path.name
        result = self.loader(digest)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('without symlinks', result.stderr)

    def test_generic_page_unsafe_check_still_executes(self):
        checker = self.repo / self.checker; text = checker.read_text()
        old = 'WARN_PATTERNS = ['
        new = 'UNSAFE.append((re.compile(r"Yes, enrollment is down", re.I), "fixture unsafe marker"))\nWARN_PATTERNS = ['
        self.assertIn(old, text); checker.write_text(text.replace(old, new, 1))
        self.git('add', self.checker); self.git('commit', '--amend', '-qm', 'synthetic unsafe probe')
        result = self.checker_run(self.write_record())
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn('adds fixture unsafe marker', result.stdout)

if __name__ == '__main__':
    unittest.main()
