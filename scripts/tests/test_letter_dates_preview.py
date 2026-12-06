"""Synthetic local fixture records only: these are not independent attestations."""
import copy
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
CANDIDATE = '7e3d2aec47c96959351ad837dc6ea9c232951e55'
SCRIPT = 'assets/js/letter-content.js'
CHECKER = 'scripts/sandbox_check.py'
TEST = 'scripts/tests/test_letter_dates_preview.py'
SOURCE = {'actor': 'FIXTURE_ACTOR', 'channel': 'FIXTURE_CHANNEL',
          'request': 'FIXTURE_REQUEST', 'approval': 'FIXTURE_APPROVAL', 'question': 'FIXTURE_QUESTION'}
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null',
           GIT_TERMINAL_PROMPT='0', PYTHONDONTWRITEBYTECODE='1')

class LetterDatesPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='letter-dates-')
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', '-c', 'core.hooksPath=/dev/null', 'clone', '-q', '--no-hardlinks',
                        '--no-checkout', str(ROOT), str(self.repo)], env=ENV, check=True, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/home-hearings-resources', CANDIDATE)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        checker = (ROOT / CHECKER).read_text()
        source_pin = hashlib.sha256(json.dumps(SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker = checker.replace('024fc6969f957dccd01756d8db9e5d9f1aa84777abfafb0a88b9fcb3f27b4540', source_pin)
        (self.repo / CHECKER).write_text(checker + '\n# synthetic fixture\n')
        (self.repo / TEST).write_bytes((ROOT / TEST).read_bytes())
        self.git('add', CHECKER, TEST)
        self.git('commit', '-qm', 'synthetic reviewed maintenance')
        self.path = Path(self.temp.name) / 'fixture-approval.json'

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), '-c', 'core.hooksPath=/dev/null',
                               '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args],
                              env=ENV, check=True, capture_output=True, text=True).stdout

    def record(self):
        return {'version': 1, 'purpose': 'letter-dates-preview', 'sandbox_id': 'home-hearings-resources',
                'source': copy.deepcopy(SOURCE), 'checkout': str(self.repo.resolve()), 'base_commit': BASE,
                'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(),
                'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()}
                          for p in (SCRIPT, CHECKER, TEST)]}

    def check(self, record=None, args=(), env_extra=None):
        self.path.write_text(json.dumps(self.record() if record is None else record))
        self.path.chmod(0o600)
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--json',
                            '--letter-dates-preview-approval-file', str(self.path),
                            '--letter-dates-preview-review-sha256', digest, *args],
                           env=dict(ENV, **(env_extra or {})), capture_output=True, text=True)
        try:
            report = json.loads(p.stdout)
        except json.JSONDecodeError:
            report = p.stdout + p.stderr
        return p.returncode, report

    def test_spoofed_origin_main_must_not_hide_candidate(self):
        self.git('update-ref', 'refs/remotes/origin/main', self.git('rev-parse', 'HEAD').strip())
        for flags in ((), ('--base', 'HEAD')):
            p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--json', *flags],
                               env=ENV, capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_candidate_cannot_escape_with_base_head_and_no_record(self):
        p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--json', '--base', 'HEAD'],
                           env=ENV, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_binding_and_provenance_reject_mismatch(self):
        original = self.record()
        for key, value in [('version', True), ('purpose', 'letter-vote-copy'), ('sandbox_id', 'other'),
                           ('source', dict(SOURCE, approval='OTHER')), ('checkout', '/other'),
                           ('base_commit', '0' * 40), ('candidate_commit', '0' * 40),
                           ('head_commit', '0' * 40), ('files', []), ('extra', True)]:
            with self.subTest(key=key):
                record = copy.deepcopy(original); record[key] = value
                code, report = self.check(record)
                self.assertNotEqual(code, 0, report)
        for value in ('HEAD', BASE, 'origin/main~1'):
            self.assertNotEqual(self.check(args=('--base', value))[0], 0, value)
        self.assertNotEqual(self.check(args=('--url', 'https://forabrighterevanston.org/sandbox/other/'))[0], 0)
        self.git('checkout', '-qb', 'sandbox/renamed')
        self.assertNotEqual(self.check()[0], 0)
        self.git('checkout', '--detach')
        self.assertEqual(self.check()[0], 0)
        self.git('remote', 'set-url', 'origin', 'https://invalid.example/not-the-site.git')
        self.assertNotEqual(self.check()[0], 0)

    def test_missing_origin_and_base_head_even_without_record(self):
        self.git('remote', 'remove', 'origin')
        for action in (None, 'renamed', 'detached'):
            if action == 'renamed':
                self.git('checkout', '-qb', 'sandbox/renamed-no-origin')
            elif action == 'detached':
                self.git('checkout', '--detach')
            for flags in (('--base', 'HEAD'), ('--base', 'origin/main')):
                with self.subTest(action=action, flags=flags):
                    p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--json', *flags],
                                       env=ENV, capture_output=True, text=True)
                    self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
                    self.assertNotEqual(self.check(args=flags)[0], 0)

    def test_changed_script_and_unrelated_commits_reject_fresh_records(self):
        for name in (SCRIPT, 'data/news.json', 'docs/unapproved.md'):
            with self.subTest(name=name):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes((p.read_bytes() if p.exists() else b'') + b'\nfixture alteration\n')
                self.git('add', name); self.git('commit', '-qm', 'fixture alteration')
                code, report = self.check()
                self.assertNotEqual(code, 0, report)
                self.git('reset', '--hard', 'HEAD~1')

    def test_stale_hash_and_head_reject_committed_checker_or_tests_changes(self):
        for name in (CHECKER, TEST):
            with self.subTest(name=name):
                record = self.record()
                p = self.repo / name; p.write_bytes(p.read_bytes() + b'\n# alteration\n')
                self.git('add', name); self.git('commit', '-qm', 'fixture alteration')
                record['head_commit'] = self.git('rev-parse', 'HEAD').strip()
                code, report = self.check(record)
                self.assertNotEqual(code, 0, report)
                self.git('reset', '--hard', 'HEAD~1')

    def test_modes_and_symlinks_rejected_even_with_fresh_records(self):
        for name in (SCRIPT, CHECKER, TEST):
            with self.subTest(name=name):
                self.git('update-index', '--chmod=+x', name)
                self.git('commit', '-qm', 'fixture executable mode')
                self.assertNotEqual(self.check()[0], 0)
                self.git('reset', '--hard', 'HEAD~1')
        p = self.repo / TEST; p.unlink(); p.symlink_to('test_hearing_approval.py')
        self.assertNotEqual(self.check()[0], 0)

    def test_dirty_index_worktree_untracked_ignored_and_hidden_flags(self):
        p = self.repo / 'data/news.json'; original = p.read_bytes()
        p.write_bytes(original + b'\n')
        self.assertNotEqual(self.check()[0], 0)
        self.git('add', 'data/news.json'); p.write_bytes(original)
        self.assertNotEqual(self.check()[0], 0)
        self.git('reset', '-q', 'HEAD', '--', 'data/news.json')
        extra = self.repo / 'untracked-fixture'; extra.write_text('fixture')
        self.assertNotEqual(self.check()[0], 0); extra.unlink()
        ignore = Path(self.temp.name) / 'ignore'; ignore.write_text('ignored-fixture\n')
        self.git('config', 'core.excludesFile', str(ignore))
        extra = self.repo / 'ignored-fixture'; extra.write_text('fixture')
        self.assertNotEqual(self.check()[0], 0); extra.unlink()
        for flag, unflag in (('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')):
            self.git('update-index', flag, 'data/news.json')
            self.assertNotEqual(self.check()[0], 0)
            self.git('update-index', unflag, 'data/news.json')

    def test_missing_record_blocks_and_record_file_permissions_apply(self):
        p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--json'], env=ENV, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        self.path.write_text(json.dumps(self.record())); self.path.chmod(0o644)
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--json', '--letter-dates-preview-approval-file', str(self.path), '--letter-dates-preview-review-sha256', digest], env=ENV, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_exact_real_candidate_and_synthetic_record_pass(self):
        code, report = self.check()
        self.assertEqual(code, 0, report)
        self.assertFalse(report['blocking'], report)
        self.assertTrue(any('preview' in note.lower() for note in report['notes']))

    def test_url_requires_the_exact_deployed_script_not_a_stale_or_redirected_one(self):
        stub = Path(self.temp.name) / 'sitecustomize.py'
        stub.write_text('''import os, urllib.request\nfrom pathlib import Path\nclass R:\n def __init__(self, url): self.url=url; self.status=200\n def __enter__(self): return self\n def __exit__(self,*args): pass\n def read(self,*args):\n  if "letter-content.js" not in self.url: return b"<html></html>"\n  if os.environ["FIXTURE_STATE"] == "stale" or (os.environ["FIXTURE_STATE"] == "split" and "?" not in self.url): return b"stale script"\n  return Path(os.environ["FIXTURE_SCRIPT"]).read_bytes()\n def geturl(self):\n  return "https://evil.example/letter-content.js" if os.environ["FIXTURE_STATE"] == "redirect" else self.url\ndef fake(req,timeout=None): return R(req.full_url)\nurllib.request.urlopen=fake\n''')
        opts = ('--url', 'https://forabrighterevanston.org/sandbox/home-hearings-resources/')
        for state, expected in [('stale', 1), ('redirect', 1), ('split', 1), ('correct', 0)]:
            env={'PYTHONPATH':self.temp.name, 'FIXTURE_SCRIPT':str(self.repo / SCRIPT), 'FIXTURE_STATE':state}
            code, report = self.check(args=opts, env_extra=env)
            self.assertEqual(code, expected, (state, report))

    def test_missing_or_wrong_independent_record_digest_blocks(self):
        self.path.write_text(json.dumps(self.record())); self.path.chmod(0o600)
        for extra in ([], ['--letter-dates-preview-review-sha256', '0' * 64]):
            p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--json',
                '--letter-dates-preview-approval-file', str(self.path), *extra], env=ENV, capture_output=True, text=True)
            self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_success_text_is_preview_only_not_vote(self):
        self.path.write_text(json.dumps(self.record())); self.path.chmod(0o600)
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        p = subprocess.run([sys.executable, str(self.repo / CHECKER),
                '--letter-dates-preview-approval-file', str(self.path), '--letter-dates-preview-review-sha256', digest], env=ENV, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('PREVIEW ONLY', p.stdout)
        self.assertNotIn('OK TO VOTE', p.stdout)

if __name__ == '__main__':
    unittest.main()
