"""Exact Enrollment hero-preview fixtures; never human authorization."""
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

class ExactDeletionsTests(unittest.TestCase):
    def test_new_stage_requires_private_digest(self):
        from scripts.sandbox_check import load_enrollment_hero_preview
        with self.assertRaisesRegex(ValueError, 'independent SHA-256'):
            load_enrollment_hero_preview(None, None, 'origin/main', None)

    def test_real_candidate_is_exactly_two_deletions(self):
        from scripts.sandbox_check import enrollment_hero_deletions_match
        def blob(rev):
            return subprocess.check_output(['git', '-C', str(ROOT), 'show', rev + ':articles/yes-enrollment-is-down/index.html'])
        old, new = blob('7742d1ed6fafe37864070099d3783dba22f1d9cd'), blob('a8d8f80ee3eda0fe3b9eaa0472c13be9db3fd428')
        self.assertTrue(enrollment_hero_deletions_match(old, new))
        self.assertFalse(enrollment_hero_deletions_match(old, new.replace(b'25.3%', b'25.4%', 1)))
        self.assertFalse(enrollment_hero_deletions_match(old, old))
        banner = '<div class="draft">Draft for review · not live</div>'.encode()
        self.assertFalse(enrollment_hero_deletions_match(old.replace(banner, b'', 1), new))
        self.assertFalse(enrollment_hero_deletions_match(old.replace(banner, banner + banner, 1), new))

class SyntheticHeroGateTests(unittest.TestCase):
    """Disposable clone uses real remote refs and strictly synthetic new records."""
    base = '8bdf5faff5086487da29ce9ea80bdd9f24d628d1'
    hosted = '7742d1ed6fafe37864070099d3783dba22f1d9cd'
    candidate = 'a8d8f80ee3eda0fe3b9eaa0472c13be9db3fd428'
    tree = '2cc01b08b5d3b24fb93c5d3e338004f562c24791'
    prior_digest = 'b6699fd50500c321a834ce254cac56c29f10d3894489e65c37de254d5206d78a'
    checker = 'scripts/sandbox_check.py'
    test = 'scripts/tests/test_enrollment_hero_preview.py'
    page = 'articles/yes-enrollment-is-down/index.html'
    fixture_source = {'actor': 'FIXTURE', 'approval': 'SYNTHETIC ONLY'}

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], check=True, capture_output=True, text=True, env=self.env).stdout

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='enrollment-hero-fixture-', dir=os.environ.get('TMPDIR'))
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0', GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid', GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=self.env, capture_output=True)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('fetch', '-q', '--no-tags', 'origin', 'main:refs/remotes/origin/main')
        self.git('checkout', '-qB', 'review/enrollment-dec11-local', self.candidate)
        for name in (self.checker, self.test): shutil.copyfile(ROOT / name, self.repo / name)
        checker = self.repo / self.checker
        token = "ENROLLMENT_HERO_SOURCE = '66c79200a6e7ae809c2b1aa17152000cba6a60f5fe1853f412196836d8cac669'"
        text = checker.read_text(); self.assertIn(token, text)
        pin = hashlib.sha256(json.dumps(self.fixture_source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(text.replace(token, "ENROLLMENT_HERO_SOURCE = '" + pin + "'", 1))
        self.git('add', self.checker, self.test); self.git('commit', '-qm', 'synthetic hero checker')
        self.head = self.git('rev-parse', 'HEAD').strip()
        self.record_path = Path(self.tmp.name) / 'synthetic.json'
        invocation = Path('/home/german/.fabian/website-drafts/enrollment-dec11-preview-1c7759/checker-invocation-7742d1e.private.txt')
        argv = shlex.split(invocation.read_text().splitlines()[1])
        self.previous = argv[argv.index('--letter-dates-preview-approval-file'):]
        self.assertEqual(len(self.previous), 72)

    def record(self):
        return {'version': 1, 'purpose': 'enrollment-hero-preview', 'sandbox_id': 'home-hearings-resources', 'source': self.fixture_source, 'checkout': str(self.repo.resolve()), 'base_commit': self.base, 'hosted_commit': self.hosted, 'candidate_commit': self.candidate, 'candidate_tree': self.tree, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'previous_record_sha256': self.prior_digest, 'files': [{'path': n, 'sha256': hashlib.sha256((self.repo / n).read_bytes()).hexdigest()} for n in (self.page, self.checker, self.test)]}

    def write_record(self, rec=None, mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if rec is None else rec)); self.record_path.chmod(mode)
        return hashlib.sha256(self.record_path.read_bytes()).hexdigest()

    def loader(self, digest):
        code = 'from scripts.sandbox_check import load_enrollment_hero_preview; import sys; load_enrollment_hero_preview(sys.argv[1], sys.argv[2], "origin/main", None)'
        return subprocess.run([sys.executable, '-c', code, str(self.record_path), digest], cwd=self.repo, env=self.env, capture_output=True, text=True)

    def check(self, digest):
        return subprocess.run([sys.executable, self.checker, '--base', 'origin/main', *self.previous, '--enrollment-hero-preview-approval-file', str(self.record_path), '--enrollment-hero-preview-review-sha256', digest], cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_full_checker_authenticates_all_historical_records(self):
        result = self.check(self.write_record())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('BLOCKING (0)', result.stdout)
        self.assertIn('PREVIEW ONLY', result.stdout)

    def test_record_digest_provenance_inventory_and_modes_fail_closed(self):
        self.write_record()
        self.assertNotEqual(self.loader('0' * 64).returncode, 0)
        for key, value in [('source', {}), ('base_commit', '0' * 40), ('hosted_commit', '0' * 40), ('candidate_tree', '0' * 40), ('head_commit', '0' * 40), ('previous_record_sha256', '0' * 64), ('files', [])]:
            record = self.record(); record[key] = value
            self.assertNotEqual(self.loader(self.write_record(record)).returncode, 0, key)
        result = self.loader(self.write_record(mode=0o644)); self.assertNotEqual(result.returncode, 0); self.assertIn('mode 0600', result.stderr)

    def test_old_records_changed_even_with_new_hash_fail(self):
        copy = Path(self.tmp.name) / 'bad-history.json'
        original = list(self.previous)
        for index in (1, 65, 69):
            self.previous = list(original)
            copy.write_bytes(Path(original[index]).read_bytes() + b' '); copy.chmod(0o600)
            self.previous[index] = str(copy); self.previous[index + 2] = hashlib.sha256(copy.read_bytes()).hexdigest()
            result = self.check(self.write_record()); self.assertNotEqual(result.returncode, 0, index)
            self.assertIn('historical', result.stdout)

    def test_untracked_ignored_hidden_and_stat_cache_fail_closed(self):
        digest = self.write_record(); exclude = Path(self.tmp.name) / 'exclude'; exclude.write_text('ignored-fixture\n')
        self.git('config', 'core.excludesFile', str(exclude))
        for name in ('untracked-fixture', 'ignored-fixture'):
            path = self.repo / name; path.write_text('x'); result = self.loader(digest)
            self.assertNotEqual(result.returncode, 0); self.assertIn('clean checkout', result.stderr); path.unlink()
        for flag, undo in (('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')):
            self.git('update-index', flag, 'data/news.json'); result = self.loader(digest)
            self.assertNotEqual(result.returncode, 0); self.assertIn('hidden index flags', result.stderr); self.git('update-index', undo, 'data/news.json')
        path = self.repo / 'README.md'; self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', 'README.md')
        old = path.read_bytes(); st = path.stat(); path.write_bytes(bytes([old[0] ^ 1]) + old[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        result = self.loader(digest); self.assertNotEqual(result.returncode, 0); self.assertIn('tracked working bytes differ', result.stderr)

    def test_symlinks_modes_unrelated_commits_and_merge_rejected(self):
        path = self.repo / 'README.md'
        for kind in ('mode', 'symlink', 'content'):
            if kind == 'mode': path.chmod(0o755)
            elif kind == 'symlink': path.unlink(); path.symlink_to('/etc/hosts')
            else: path.write_bytes(path.read_bytes() + b'x')
            self.git('add', 'README.md'); self.git('commit', '--amend', '-qm', 'synthetic drift')
            result = self.loader(self.write_record()); self.assertNotEqual(result.returncode, 0); self.assertIn('three-path inventory mismatch', result.stderr)
            self.git('reset', '--hard', self.head)
        tree = self.git('rev-parse', 'HEAD^{tree}').strip()
        second = self.git('commit-tree', tree, '-p', self.candidate, '-m', 'synthetic second').strip()
        merge = self.git('commit-tree', tree, '-p', self.candidate, '-p', second, '-m', 'synthetic merge').strip()
        self.git('reset', '--hard', merge); result = self.loader(self.write_record())
        self.assertNotEqual(result.returncode, 0); self.assertIn('sole parents', result.stderr)

    def test_private_record_parent_symlink_and_generic_unsafe_page(self):
        digest = self.write_record(); link = Path(self.tmp.name) / 'link'; link.symlink_to(self.record_path.parent, target_is_directory=True)
        real = self.record_path; self.record_path = link / real.name
        result = self.loader(digest); self.assertNotEqual(result.returncode, 0); self.assertIn('without symlinks', result.stderr)
        self.record_path = real
        checker = self.repo / self.checker; text = checker.read_text(); marker = 'WARN_PATTERNS = ['
        self.assertIn(marker, text); checker.write_text(text.replace(marker, 'UNSAFE.append((re.compile(r"Yes, enrollment is down", re.I), "fixture unsafe marker"))\n' + marker, 1))
        self.git('add', self.checker); self.git('commit', '--amend', '-qm', 'synthetic unsafe probe')
        result = self.check(self.write_record()); self.assertNotEqual(result.returncode, 0); self.assertIn('adds fixture unsafe marker', result.stdout)

if __name__ == '__main__': unittest.main()
