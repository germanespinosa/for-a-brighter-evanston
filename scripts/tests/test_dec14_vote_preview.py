"""Synthetic Dec 14 preview record: test fixture, never human authorization."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
HOSTED = '62cf20fed3c7568f2038f52df3a528b0a6f42015'
INTERMEDIATE = 'eac798dbd47776c54d8336e93d76a59043cf25ba'
LIVE = 'a35cbf93ebff1dedaf495c4a85780c849c805943'
CHECKER = 'scripts/sandbox_check.py'
TEST = 'scripts/tests/test_dec14_vote_preview.py'
INVOCATION = Path('/home/german/.fabian/website-drafts/dec14-vote-preview-eac798/original-checker-invocation.private.txt')
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', GIT_OPTIONAL_LOCKS='0', GIT_AUTHOR_NAME='Fixture', GIT_AUTHOR_EMAIL='fixture@example.invalid', GIT_COMMITTER_NAME='Fixture', GIT_COMMITTER_EMAIL='fixture@example.invalid')

class Dec14VotePreviewTests(unittest.TestCase):
    def git(self, *args, input=None):
        p = subprocess.run(['git', '-C', str(self.repo), *args], input=input, text=True, capture_output=True, env=ENV, check=True)
        return p.stdout

    def setUp(self):
        self.assertTrue(INVOCATION.is_file(), 'original 16 record invocation is required')
        args = shlex.split(INVOCATION.read_text().splitlines()[1])
        self.original = args[args.index('--letter-dates-preview-approval-file'):]
        self.assertEqual(len(self.original), 64)
        self.tmp = tempfile.TemporaryDirectory(prefix='dec14-check-fixture-')
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('fetch', '--quiet', '--no-tags', str(ROOT), '+refs/remotes/origin/main:refs/remotes/origin/main')
        self.assertEqual(self.git('rev-parse', 'origin/main').strip(), LIVE)
        tree = self.git('rev-parse', INTERMEDIATE + '^{tree}').strip()
        self.candidate = self.git('commit-tree', tree, '-p', HOSTED, '-m', 'synthetic squashed content').strip()
        self.git('checkout', '-qB', 'review/dec14-vote-preview-local', self.candidate)
        source = json.loads(Path(self.original[-3]).read_text())['source']
        source.update(dec14_actor='FIXTURE_ACTOR', dec14_channel='FIXTURE_CHANNEL', dec14_question_actor='FIXTURE_BOT', dec14_request='FIXTURE_REQUEST', dec14_question='FIXTURE_QUESTION', dec14_approval='FIXTURE_APPROVAL', dec14_calendar='FIXTURE_CALENDAR')
        self.source = source
        checker = (ROOT / CHECKER).read_text()
        checker = re.sub(r"(?m)^DEC14_CANDIDATE = '[^']+'$", "DEC14_CANDIDATE = '" + self.candidate + "'", checker)
        pin = hashlib.sha256(json.dumps(source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker = re.sub(r"(?m)^DEC14_SOURCE_DIGEST = '[^']+'$", "DEC14_SOURCE_DIGEST = '" + pin + "'", checker)
        (self.repo / CHECKER).write_text(checker)
        (self.repo / TEST).write_bytes((ROOT / TEST).read_bytes())
        self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic checker review')
        self.head = self.git('rev-parse', 'HEAD').strip()
        self.record_path = Path(self.tmp.name) / 'fixture.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', '--diff-filter=AM', '103d9c5e757feb9704744eede078255b12804858...HEAD').splitlines()
        return {'version': 1, 'purpose': 'dec14-vote-preview', 'sandbox_id': 'home-hearings-resources', 'source': self.source.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': LIVE, 'candidate_commit': self.candidate, 'candidate_tree': self.git('rev-parse', self.candidate + '^{tree}').strip(), 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'deletions': ['assets/files/d65-closure-hearing-2026-12-' + day + '.ics' for day in ('01', '03', '08')], 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), original=None, mode=0o600, digest=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record))
        self.record_path.chmod(mode)
        if digest is None: digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        args = [sys.executable, str(self.repo / CHECKER), '--base', 'origin/main'] + (self.original if original is None else original)
        args += ['--dec14-vote-preview-approval-file', str(self.record_path), '--dec14-vote-preview-review-sha256', digest]
        p = subprocess.run(args + list(extra), cwd=self.repo, env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_calendar_candidate_is_preview_only(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('BLOCKING (0)', output)
        self.assertIn('OK FOR PREVIEW ONLY', output)
        self.assertIn('Direct current-main comparison:', output)

    def test_record_digest_mode_and_historical_chain(self):
        code, out = self.check(digest='0' * 64)
        self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', out)
        code, out = self.check(mode=0o644)
        self.assertNotEqual(code, 0); self.assertIn('mode 0600', out)
        bad = Path(self.tmp.name) / 'corrupt.json'
        for index in (0, 60):
            bad.write_bytes(Path(self.original[index + 1]).read_bytes() + b' '); bad.chmod(0o600)
            arguments = list(self.original); arguments[index + 1] = str(bad)
            arguments[index + 3] = hashlib.sha256(bad.read_bytes()).hexdigest()
            code, out = self.check(original=arguments)
            self.assertNotEqual(code, 0); self.assertIn('historical', out)

    def test_untracked_ignored_and_hidden_index(self):
        exclude = Path(self.tmp.name) / 'exclude'; exclude.write_text('ignored-file\n')
        self.git('config', 'core.excludesFile', str(exclude))
        for name in ('untracked-file', 'ignored-file'):
            p = self.repo / name; p.write_text('x')
            code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', out); p.unlink()
        for flag, undo in (('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')):
            self.git('update-index', flag, 'data/news.json')
            code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', out)
            self.git('update-index', undo, 'data/news.json')

    def test_staged_mode_symlink_and_unrelated_change(self):
        p = self.repo / 'README.md'; p.write_bytes(p.read_bytes() + b' '); self.git('add', 'README.md')
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', out)
        self.git('reset', '--hard', self.head)
        name = 'assets/css/home-598.css'; p = self.repo / name
        for kind in ('mode', 'symlink', 'content'):
            if kind == 'mode': p.chmod(0o755)
            elif kind == 'symlink': p.unlink(); p.symlink_to('/etc/hosts')
            else: p.write_bytes(p.read_bytes() + b'\nbody{color:red}')
            self.git('add', name); self.git('commit', '--amend', '-qm', 'drift')
            code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Dec14 test', out)
            self.git('reset', '--hard', self.head)

    def test_stat_cache_drift(self):
        name = 'README.md'; p = self.repo / name
        self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(p, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', name)
        old = p.read_bytes(); st = p.stat(); p.write_bytes(bytes([old[0] ^ 1]) + old[1:]); os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('tracked working bytes differ', out)

    def test_wrong_base_branch_origin_and_merge(self):
        code, out = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', out)
        self.git('checkout', '-qb', 'renamed'); code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', out)
        self.git('checkout', 'review/dec14-vote-preview-local')
        self.git('remote', 'set-url', '--add', '--push', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', out)
        self.git('config', '--unset-all', 'remote.origin.pushurl')
        tree = self.git('rev-parse', 'HEAD^{tree}').strip()
        second = self.git('commit-tree', tree, '-p', self.candidate, '-m', 'second').strip()
        merge = self.git('commit-tree', tree, '-p', self.candidate, '-p', second, '-m', 'merge').strip()
        self.git('reset', '--hard', merge)
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('sole parents', out)

    def test_generic_unsafe_page_guard_still_runs(self):
        checker = self.repo / CHECKER; text = checker.read_text()
        before = 'WARN_PATTERNS = ['
        after = 'UNSAFE.append((re.compile(r"Hearings concluded", re.I), "fixture unsafe marker"))\nWARN_PATTERNS = ['
        self.assertIn(before, text); checker.write_text(text.replace(before, after, 1))
        self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic unsafe probe')
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('adds fixture unsafe marker', out)

    def rebind_mutated_candidate(self, name, transform):
        self.git('checkout', '--detach', self.candidate)
        p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(transform(p.read_bytes() if p.exists() else b''))
        self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic mutated content')
        self.candidate = self.git('rev-parse', 'HEAD').strip()
        tree = self.git('rev-parse', 'HEAD^{tree}').strip()
        self.git('checkout', '-qB', 'review/dec14-vote-preview-local', self.candidate)
        checker = (ROOT / CHECKER).read_text()
        for constant, value in [('DEC14_CANDIDATE', self.candidate), ('DEC14_TREE', tree), ('DEC14_SOURCE_DIGEST', hashlib.sha256(json.dumps(self.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest())]:
            checker = re.sub(r'(?m)^' + constant + r" = '[^']+'$", constant + " = '" + value + "'", checker)
        (self.repo / CHECKER).write_text(checker); (self.repo / TEST).write_bytes((ROOT / TEST).read_bytes())
        self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic rebound review')

    def test_rebound_candidate_still_rejects_wrong_query(self):
        self.rebind_mutated_candidate('home/write-to-the-board-issue/index.html', lambda x: x.replace(b'?v=dec14-hearings', b'?v=other'))
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('only the exact cache query', out)

    def test_rebound_candidate_still_rejects_changed_calendar(self):
        self.rebind_mutated_candidate('assets/files/d65-board-meeting-2026-12-14-en.ics', lambda x: x.replace(b'DTEND:20261215T020000Z', b'DTEND:20261215T030000Z'))
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('approved asset digest mismatch', out)

    def test_rebound_candidate_still_rejects_other_script(self):
        self.rebind_mutated_candidate('assets/js/unapproved.js', lambda x: b'alert(1)')
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('sandbox content inventory mismatch', out)

class ServedLetterScriptTests(unittest.TestCase):
    def test_exact_url_bytes_and_redirects(self):
        from scripts.sandbox_check import served_letter_problem
        class Response:
            status = 200
            def __init__(self, url, data): self.url, self.data = url, data
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def geturl(self): return self.url
            def read(self, limit): return self.data
        url = 'https://example.invalid/sandbox/assets/js/letter-content.js?v=dec14-hearings'
        for returned_url, data, passes in ((url, b'expected', True), (url, b'old', False), (url + '&redirected=1', b'expected', False)):
            with self.subTest(returned_url=returned_url, data=data):
                with patch('urllib.request.urlopen', return_value=Response(returned_url, data)) as call:
                    problem = served_letter_problem(url, b'expected')
                    self.assertEqual(problem is None, passes)
                    self.assertEqual(call.call_args.args[0].full_url, url)

if __name__ == '__main__': unittest.main()
