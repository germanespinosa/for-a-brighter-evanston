"""Synthetic Numbers records are fixtures, not independent human attestations."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
BASE = '103d9c5e757feb9704744eede078255b12804858'
CANDIDATE = 'ba0c6bf484020ac93ae7c413c60d21f82f13340b'
OLD = Path('/home/german/.fabian/website-drafts/letter-dates-1796510935/preview-authorization.json')
OLD_DIGEST = '465f5f2fb04db55aa504dabac18f5a76512130c155c1ab876422baa8e1525cc9'
CHECKER = 'scripts/sandbox_check.py'
TEST = 'scripts/tests/test_numbers_preview.py'
ARTICLE = 'articles/numbers-that-arent-real/index.html'
CSS = 'assets/css/numbers-that-arent-real.css'
CARD = 'assets/img/share-numbers-draft-en-332b11228b.jpg'
LETTER = 'assets/js/letter-content.js'
SOURCE = {'actor': 'FIXTURE_ACTOR', 'channel': 'FIXTURE_CHANNEL', 'request': 'FIXTURE_REQUEST', 'styling_approval': 'FIXTURE_STYLING', 'styling_question': 'FIXTURE_QUESTION', 'placeholder_approval': 'FIXTURE_PLACEHOLDERS', 'checker_approval': 'FIXTURE_CHECKER'}
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_TERMINAL_PROMPT='0', PYTHONDONTWRITEBYTECODE='1')

class NumbersPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='numbers-preview-')
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/numbers-combined-preview', CANDIDATE)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        for name in (CHECKER, TEST):
            (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = (self.repo / CHECKER).read_text()
        fixture_pin = hashlib.sha256(json.dumps(SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        (self.repo / CHECKER).write_text(checker.replace('d4595c31f7f195ecdd26fbc59fa509fb8be7e8423de7793343e6ca003778152c', fixture_pin))
        self.git('add', CHECKER, TEST)
        self.git('commit', '-qm', 'synthetic checker and test review')
        self.record_path = Path(self.temp.name) / 'numbers.json'

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), '-c', 'core.hooksPath=/dev/null', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args], check=True, env=ENV, capture_output=True, text=True).stdout

    def record(self):
        return {'version': 1, 'purpose': 'numbers-combined-preview', 'sandbox_id': 'home-hearings-resources', 'source': SOURCE.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': BASE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in (ARTICLE, CSS, CARD, LETTER, CHECKER, TEST)]}

    def check(self, record=None, extra=(), old_digest=OLD_DIGEST, numbers_digest=True, with_records=True):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        args = [sys.executable, str(self.repo / CHECKER)]
        if with_records:
            args += ['--letter-dates-preview-approval-file', str(OLD), '--letter-dates-preview-review-sha256', old_digest, '--numbers-preview-approval-file', str(self.record_path)]
            if numbers_digest:
                args += ['--numbers-preview-review-sha256', digest]
        p = subprocess.run(args + list(extra), env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_candidate_with_two_records_is_preview_only(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        code_snippet = 'import sys; from scripts.sandbox_check import load_numbers_preview; load_numbers_preview(*sys.argv[1:])'
        common = [sys.executable, '-c', code_snippet, str(self.record_path), digest, str(OLD), OLD_DIGEST, 'origin/main']
        good = subprocess.run(common + ['https://forabrighterevanston.org/sandbox/home-hearings-resources/'], cwd=self.repo, env=ENV, capture_output=True, text=True)
        bad = subprocess.run(common + ['https://forabrighterevanston.org/sandbox/numbers-combined-preview/'], cwd=self.repo, env=ENV, capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn('OK FOR PREVIEW ONLY (vote/publication held)', output)
        self.assertNotIn('OK TO VOTE', output)
        article = (self.repo / ARTICLE).read_text()
        self.assertEqual(article.count('href="#"'), 5)
        self.assertIn('DRAFT FOR REVIEW', article)
        self.assertIn('lang: en', article)
        self.assertIn('five source-link placeholders remain', output)

    def test_base_head_and_absent_or_invalid_digests_are_blocked(self):
        for opts in ({'with_records': False, 'extra': ('--base', 'HEAD')}, {'extra': ('--base', 'HEAD')}, {'old_digest': '0' * 64}, {'numbers_digest': False}):
            with self.subTest(opts=opts): self.assertNotEqual(self.check(**opts)[0], 0)

    def test_record_scope_and_provenance_are_exact(self):
        for key, value in [('version', True), ('purpose', 'publication'), ('source', dict(SOURCE, request='other')), ('checkout', '/other'), ('candidate_commit', '0'*40), ('head_commit', '0'*40), ('base_commit', '0'*40), ('files', []), ('extra', True)]:
            r = self.record(); r[key] = value
            with self.subTest(key=key): self.assertNotEqual(self.check(record=r)[0], 0)
        r = self.record(); r['files'].append({'path': 'docs/other.md', 'sha256': '0' * 64})
        self.assertNotEqual(self.check(record=r)[0], 0)

    def test_corrupt_or_missing_historical_digest_is_rejected(self):
        for digest in ('', '0' * 64):
            self.assertNotEqual(self.check(old_digest=digest)[0], 0)
        fake = Path(self.temp.name) / 'old-corrupt.json'
        fake.write_bytes(OLD.read_bytes() + b' '); fake.chmod(0o600)
        bad_digest = hashlib.sha256(fake.read_bytes()).hexdigest()
        self.record_path.write_text(json.dumps(self.record())); self.record_path.chmod(0o600)
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--letter-dates-preview-approval-file', str(fake), '--letter-dates-preview-review-sha256', bad_digest, '--numbers-preview-approval-file', str(self.record_path), '--numbers-preview-review-sha256', digest], env=ENV, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_unrelated_or_changed_pinned_files_are_rejected(self):
        for name, addition in [(ARTICLE, b'\n<script>alert(1)</script>'), (LETTER, b'\n// altered'), (CSS, b'\nbody {color:red}'), ('docs/unauthorized.md', b'no')]:
            with self.subTest(name=name):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes((p.read_bytes() if p.exists() else b'') + addition)
                self.git('add', name); self.git('commit', '-qm', 'unsafe fixture')
                self.assertNotEqual(self.check()[0], 0)
                self.git('reset', '--hard', 'HEAD~1')

    def test_wrong_origin_branch_and_detached_are_rejected(self):
        self.git('remote', 'set-url', 'origin', 'https://invalid.example/not-site.git'); self.assertNotEqual(self.check()[0], 0)
        self.git('remote', 'remove', 'origin'); self.assertNotEqual(self.check()[0], 0)
        self.git('remote', 'add', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git'); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        self.git('checkout', '-qb', 'sandbox/renamed'); self.assertNotEqual(self.check()[0], 0)
        self.git('checkout', '--detach'); self.assertNotEqual(self.check()[0], 0)

    def test_dirty_untracked_ignored_hidden_flags_and_modes_are_rejected(self):
        p = self.repo / ARTICLE; original = p.read_bytes(); p.write_bytes(original+b' '); self.assertNotEqual(self.check()[0], 0); self.git('add', ARTICLE); self.assertNotEqual(self.check()[0], 0); self.git('reset', '--hard', 'HEAD')
        extra = self.repo / 'untracked-fixture'; extra.write_text('x'); self.assertNotEqual(self.check()[0], 0); extra.unlink()
        ignored = Path(self.temp.name) / 'ignore'; ignored.write_text('ignored-fixture\n'); self.git('config', 'core.excludesFile', str(ignored)); extra = self.repo / 'ignored-fixture'; extra.write_text('x'); self.assertNotEqual(self.check()[0], 0); extra.unlink()
        for flag, undo in [('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')]:
            self.git('update-index', flag, 'data/news.json'); self.assertNotEqual(self.check()[0], 0); self.git('update-index', undo, 'data/news.json')
        self.git('update-index', '--chmod=+x', ARTICLE); self.git('commit', '-qm', 'executable'); self.assertNotEqual(self.check()[0], 0); self.git('reset', '--hard', 'HEAD~1')
        p = self.repo / CSS; p.unlink(); p.symlink_to('/etc/hosts'); self.git('add', CSS); self.git('commit', '-qm', 'symlink'); self.assertNotEqual(self.check()[0], 0)

if __name__ == '__main__': unittest.main()
