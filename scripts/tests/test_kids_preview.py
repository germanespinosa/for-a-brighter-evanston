"""Synthetic review records are fixtures, never independent authorization."""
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
CANDIDATE = 'cf123291b7e1a3d591f25893f94e127b0183d5eb'
CHECKER = 'scripts/sandbox_check.py'
TEST = 'scripts/tests/test_kids_preview.py'
LD = '465f5f2fb04db55aa504dabac18f5a76512130c155c1ab876422baa8e1525cc9'
ND = '627a0b1e728a709d271a3c0585689e95c0b4e5af349493cdb538cc447e1a5664'
def historical_record(glob_pattern, digest):
    matches = [p for p in (Path.home() / '.fabian/website-drafts').glob(glob_pattern)
               if hashlib.sha256(p.read_bytes()).hexdigest() == digest]
    return str(matches[0]) if len(matches) == 1 else ''

LETTER = historical_record('letter-dates-*/preview-authorization.json', LD)
NUMBERS = historical_record('numbers-article-*/preview-authorization.json', ND)
SOURCE = {'actor': 'FIXTURE_ACTOR', 'channel': 'FIXTURE_CHANNEL', 'navigation_question': 'FIXTURE_NAV_QUESTION', 'navigation_approval': 'FIXTURE_NAV_APPROVAL', 'originals': 'FIXTURE_ORIGINALS', 'approval_question': 'FIXTURE_QUESTION', 'approval': 'FIXTURE_APPROVAL', 'english_sha256': 'fixture-english', 'spanish_sha256': 'fixture-spanish', 'numbers_revision_question': 'FIXTURE_NUMBERS_QUESTION', 'numbers_revision_approval': 'FIXTURE_NUMBERS_APPROVAL', 'numbers_revised_sha256': 'fixture-numbers'}
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='/dev/null', GIT_TERMINAL_PROMPT='0', PYTHONDONTWRITEBYTECODE='1')

@unittest.skipUnless(LETTER and NUMBERS, 'historical private records missing or ambiguous')
class KidsPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='kids-preview-')
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/kids-preview-staging', CANDIDATE)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        for name in (CHECKER, TEST):
            (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        fixture_pin = hashlib.sha256(json.dumps(SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace('ac158ad55a22e6646eccef112db256bab19d99ec0b6d5d4f29bc084a566b3c9e', fixture_pin))
        self.git('add', CHECKER, TEST)
        self.git('commit', '-qm', 'synthetic checker review')
        self.record_path = Path(self.temp.name) / 'synthetic.json'

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), '-c', 'core.hooksPath=/dev/null', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.test', *args], check=True, env=ENV, capture_output=True, text=True).stdout

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'kids-combined-preview', 'sandbox_id': 'home-hearings-resources', 'source': SOURCE.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': BASE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), number_file=NUMBERS, number_digest=ND, letter_file=LETTER, letter_digest=LD, digest_override=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = digest_override if digest_override is not None else hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        args = [sys.executable, str(self.repo / CHECKER), '--letter-dates-preview-approval-file', letter_file, '--letter-dates-preview-review-sha256', letter_digest, '--numbers-preview-approval-file', number_file, '--numbers-preview-review-sha256', number_digest, '--kids-preview-approval-file', str(self.record_path), '--kids-preview-review-sha256', digest]
        p = subprocess.run(args + list(extra), env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_candidate_is_preview_only_with_three_records(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('OK FOR PREVIEW ONLY (vote/publication held)', output)
        self.assertIn('six source-link placeholders', output)
        self.assertIn('two Kids brief', output)
        self.assertIn('three missing videos', output)
        self.assertIn('Spanish', output)
        self.assertEqual((self.repo / 'articles/numbers-that-arent-real/index.html').read_text().count('href="#"'), 6)
        self.assertEqual(hashlib.sha256((self.repo / 'assets/files/stern-grohman-letter-to-board-2026-11-30.pdf').read_bytes()).hexdigest(), 'e2d20ea7b2d12749202084191cc076f15114ab54373f5cc5a6ca7abb9e8b90d0')

    def test_record_digest_scope_and_historical_records(self):
        code, output = self.check(digest_override='0'*64)
        self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
        for key, value in [('version', True), ('purpose', 'publication'), ('source', dict(SOURCE, approval='wrong')), ('checkout', '/other'), ('candidate_commit', '0'*40), ('head_commit', '0'*40), ('base_commit', '0'*40), ('files', []), ('extra', True)]:
            r = self.record(); r[key] = value
            with self.subTest(key=key):
                code, output = self.check(record=r)
                self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        for file, arg, digest_arg in [(LETTER, 'letter_file', 'letter_digest'), (NUMBERS, 'number_file', 'number_digest')]:
            fake = Path(self.temp.name) / ('corrupt-' + arg)
            fake.write_bytes(Path(file).read_bytes() + b' '); fake.chmod(0o600)
            opts = {arg: str(fake), digest_arg: hashlib.sha256(fake.read_bytes()).hexdigest()}
            code, output = self.check(**opts)
            self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_base_branch_origin_and_url_fail_closed(self):
        code, output = self.check(extra=('--base', 'HEAD'))
        self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', '-qb', 'sandbox/renamed')
        code, output = self.check(extra=('--base', 'HEAD'))
        self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', '--detach')
        code, output = self.check(extra=('--base', 'HEAD'))
        self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'sandbox/kids-preview-staging')
        self.git('remote', 'set-url', 'origin', 'https://invalid.example/site')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin or base mismatch', output)
        self.git('remote', 'remove', 'origin')
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates', output)
        code, output = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates', output)
        self.git('remote', 'add', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        self.check()
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        snippet = 'import sys; from scripts.sandbox_check import load_kids_preview; load_kids_preview(*sys.argv[1:])'
        args = [sys.executable, '-c', snippet, str(self.record_path), digest, NUMBERS, ND, LETTER, LD, 'origin/main']
        good = subprocess.run(args + ['https://forabrighterevanston.org/sandbox/home-hearings-resources/'], cwd=self.repo, env=ENV, capture_output=True, text=True)
        bad = subprocess.run(args + ['https://forabrighterevanston.org/sandbox/kids-preview-staging/'], cwd=self.repo, env=ENV, capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertNotEqual(bad.returncode, 0); self.assertIn('sandbox URL mismatch', bad.stderr)

    def test_changed_files_hidden_index_and_modes_are_rejected(self):
        article = 'articles/the-kids-this-plan-overlooks/index.html'
        p = self.repo / article; original = p.read_bytes(); p.write_bytes(original + b' ')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('add', article)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('reset', '--hard', 'HEAD')
        extra = self.repo / 'untracked-fixture'; extra.write_text('x')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()
        ignore = Path(self.temp.name) / 'ignore'; ignore.write_text('ignored-fixture\n')
        self.git('config', 'core.excludesFile', str(ignore)); extra = self.repo / 'ignored-fixture'; extra.write_text('x')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()
        for flag, undo in [('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')]:
            self.git('update-index', flag, 'data/news.json')
            code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output)
            self.git('update-index', undo, 'data/news.json')
        for name, addition in [(article, b'\n<script>alert(1)</script>'), ('assets/css/kids-overlooked.css', b'\nbody{color:red}'), ('assets/css/campaign.css', b'\nbody{color:red}'), ('assets/css/numbers-that-arent-real.css', b'\nbody{color:red}'), ('assets/js/letter-content.js', b'\n// drift'), ('articles/numbers-that-arent-real/index.html', b'\ndrift'), ('assets/files/stern-grohman-letter-to-board-2026-11-30.pdf', b'corrupt'), ('docs/unauthorized.md', b'no')]:
            with self.subTest(name=name):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes((p.read_bytes() if p.exists() else b'') + addition)
                self.git('add', name); self.git('commit', '-qm', 'unsafe fixture')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids tests', output)
                self.git('reset', '--hard', 'HEAD~1')
        (self.repo / article).chmod(0o755)
        self.git('add', article); self.git('commit', '-qm', 'executable')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids tests', output)
        self.git('reset', '--hard', 'HEAD~1')
        p = self.repo / 'assets/css/kids-overlooked.css'; p.unlink(); p.symlink_to('/etc/hosts')
        self.git('add', 'assets/css/kids-overlooked.css'); self.git('commit', '-qm', 'symlink')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids tests', output)

    def test_generic_page_safety_still_runs_on_new_kids_page(self):
        checker = self.repo / CHECKER
        checker.write_text(checker.read_text().replace('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"the kids this plan overlooks", re.I), "test unsafe marker"))\nWARN_PATTERNS = ['))
        self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic generic-check probe')
        code, output = self.check()
        self.assertNotEqual(code, 0); self.assertIn('adds test unsafe marker', output)

    def test_pdf_hash_is_independently_checked(self):
        checker = self.repo / CHECKER
        checker.write_text(checker.read_text().replace('e2d20ea7b2d12749202084191cc076f15114ab54373f5cc5a6ca7abb9e8b90d0', '0' * 64))
        self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic digest probe')
        code, output = self.check()
        self.assertNotEqual(code, 0); self.assertIn('Kids PDF digest mismatch', output)

    def test_all_three_css_scopes_are_checked(self):
        checker = self.repo / CHECKER
        original = checker.read_text()
        for name, token in [('assets/css/campaign.css', "(SITE_UPDATE_CSS, '.cx', True)"),
                            ('assets/css/kids-overlooked.css', "(KIDS_CSS, '.kids-article', False)"),
                            ('assets/css/numbers-that-arent-real.css', "(NUMBERS_CSS, '.numbers-article', False)")]:
            with self.subTest(name=name):
                self.assertIn(token, original)
                checker.write_text(original.replace(token, token.replace(token.split("'")[1], '.fixture-not-present')))
                self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic scope probe')
                code, output = self.check()
                self.assertNotEqual(code, 0); self.assertIn(name + ':', output)

HEADLINE_CANDIDATE = '32afd2e81c8f9f706f8dbc02bcbb5fc43c041caa'
HEADLINE_SOURCE_PIN = '756532535cf1c232696295b4c3c92627c1327fa4dd12ffa8dc2d75c92bc0ec0c'
PREVIOUS_KIDS_DIGEST = 'be8d9852e6538ce6e393b2f5bdbd093705f24d6aeabb15655242f6e1a59b73f4'
PREVIOUS_KIDS = historical_record('kids-article-*/preview-authorization.json', PREVIOUS_KIDS_DIGEST)
HEADLINE_SOURCE = dict(SOURCE, headline_request='FIXTURE_HEADLINE_REQUEST')

@unittest.skipUnless(LETTER and NUMBERS and PREVIOUS_KIDS, 'historical private records missing or ambiguous')
class HeadlinePreviewTests(unittest.TestCase):
    git = KidsPreviewTests.git

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='headline-preview-')
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/kids-preview-staging', HEADLINE_CANDIDATE)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        for name in (CHECKER, TEST):
            (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        fixture_pin = hashlib.sha256(json.dumps(HEADLINE_SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(HEADLINE_SOURCE_PIN, fixture_pin))
        self.git('add', CHECKER, TEST)
        self.git('commit', '-qm', 'synthetic headline checker review')
        self.original_head = self.git('rev-parse', 'HEAD').strip()
        self.record_path = Path(self.temp.name) / 'synthetic.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'kids-headline-preview', 'sandbox_id': 'home-hearings-resources', 'source': HEADLINE_SOURCE.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': BASE, 'candidate_commit': HEADLINE_CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, previous_file=PREVIOUS_KIDS, previous_digest=PREVIOUS_KIDS_DIGEST):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = digest_override if digest_override is not None else hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        args = [sys.executable, str(self.repo / CHECKER), '--letter-dates-preview-approval-file', LETTER, '--letter-dates-preview-review-sha256', LD, '--numbers-preview-approval-file', NUMBERS, '--numbers-preview-review-sha256', ND, '--kids-preview-approval-file', previous_file, '--kids-preview-review-sha256', previous_digest, '--kids-headline-preview-approval-file', str(self.record_path), '--kids-headline-preview-review-sha256', digest]
        p = subprocess.run(args + list(extra), env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_headline_candidate_is_preview_only(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('OK FOR PREVIEW ONLY (vote/publication held)', output)
        self.assertIn('six source-link placeholders', output)
        self.assertIn('two Kids brief', output)
        self.assertIn('three missing videos', output)

    def test_record_digests_and_provenance_fail_closed(self):
        code, output = self.check(digest_override='0' * 64)
        self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
        for key, value in [('source', dict(HEADLINE_SOURCE, headline_request='WRONG')), ('checkout', '/other'), ('candidate_commit', '0' * 40), ('head_commit', '0' * 40), ('files', []), ('extra', True)]:
            with self.subTest(key=key):
                record = self.record(); record[key] = value
                code, output = self.check(record=record)
                self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        corrupt = Path(self.temp.name) / 'corrupt-previous.json'
        corrupt.write_bytes(Path(PREVIOUS_KIDS).read_bytes() + b' '); corrupt.chmod(0o600)
        code, output = self.check(previous_file=str(corrupt))
        self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
        code, output = self.check(previous_file=str(corrupt), previous_digest=hashlib.sha256(corrupt.read_bytes()).hexdigest())
        self.assertNotEqual(code, 0); self.assertIn('historical Kids record provenance mismatch', output)

    def test_base_origin_url_and_index_fail_closed(self):
        code, output = self.check(extra=('--base', 'HEAD'))
        self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        no_records = subprocess.run([sys.executable, str(self.repo / CHECKER), '--base', 'HEAD'], env=ENV, capture_output=True, text=True)
        self.assertNotEqual(no_records.returncode, 0); self.assertIn('Invalid letter dates preview approval', no_records.stdout)
        self.git('remote', 'remove', 'origin'); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        self.git('remote', 'add', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        self.check()
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        snippet = 'import sys; from scripts.sandbox_check import load_kids_preview; load_kids_preview(*sys.argv[1:9], *sys.argv[9:11], True)'
        common = [sys.executable, '-c', snippet, PREVIOUS_KIDS, PREVIOUS_KIDS_DIGEST, NUMBERS, ND, LETTER, LD, 'origin/main']
        for url, success in [('https://forabrighterevanston.org/sandbox/home-hearings-resources/', True), ('https://forabrighterevanston.org/sandbox/kids-preview-staging/', False)]:
            p = subprocess.run(common + [url, str(self.record_path), digest], cwd=self.repo, env=ENV, capture_output=True, text=True)
            self.assertEqual(p.returncode == 0, success, p.stderr)
            if not success: self.assertIn('sandbox URL mismatch', p.stderr)
        article = 'articles/the-kids-this-plan-overlooks/index.html'
        with (self.repo / article).open('ab') as stream: stream.write(b' ')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('add', article)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('reset', '--hard', self.original_head)
        for flag, undo in [('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')]:
            self.git('update-index', flag, 'data/news.json')
            code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output)
            self.git('update-index', undo, 'data/news.json')
        ignore = Path(self.temp.name) / 'ignore'; ignore.write_text('ignored-fixture\n')
        self.git('config', 'core.excludesFile', str(ignore)); extra = self.repo / 'ignored-fixture'; extra.write_text('x')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()
        extra = self.repo / 'untracked-fixture'; extra.write_text('x')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()

    def test_extra_committed_content_and_unsafe_html_rejected(self):
        for name, payload in [('articles/the-kids-this-plan-overlooks/index.html', b'\n<script>alert(1)</script>'), ('assets/css/kids-overlooked.css', b'\nbody{color:red}'), ('docs/fixture.md', b'not authorized')]:
            with self.subTest(name=name):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes((p.read_bytes() if p.exists() else b'') + payload)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic extra-change probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids tests may change after headline', output)
                self.git('reset', '--hard', self.original_head)

    def test_exact_substitution_historical_scope_and_generic_html_checks(self):
        checker = self.repo / CHECKER
        original = checker.read_text()
        probes = [
            ("hundreds of high-need kids.</span></h1>", "not the approved headline</span></h1>", 'headline must be the exact approved substitution'),
            ('font-size:clamp(32px,10vw,64px)', 'font-size:clamp(31px,10vw,64px)', 'headline must be the exact approved substitution'),
            ("(SITE_UPDATE_CSS, '.cx', True)", "(SITE_UPDATE_CSS, '.fixture-wrong', True)", 'historical Kids scope'),
            ('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"hundreds of high-need kids", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker')]
        for old, new, expected in probes:
            with self.subTest(expected=expected):
                self.assertIn(old, original)
                checker.write_text(original.replace(old, new, 1))
                self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic validation probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, output)

if __name__ == '__main__': unittest.main()
