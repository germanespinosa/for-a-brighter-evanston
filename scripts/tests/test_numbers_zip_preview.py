"""Synthetic records are test fixtures, not independent human authorization."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.tests.test_kids_preview import (BASE, CHECKER, ENV, LETTER, LD, NUMBERS, ND,
    PREVIOUS_KIDS, PREVIOUS_KIDS_DIGEST, HEADLINE_SOURCE, KidsPreviewTests, historical_record)

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = '56b81dafabcff2bbb90975ab6919830e4e643668'
TEST = 'scripts/tests/test_numbers_zip_preview.py'
HEADLINE_DIGEST = 'c5202d382f998836c2d00cfe8e0c36d306b9d2de15df3cef3662ad49f3c5bcfb'
HEADLINE = historical_record('kids-headline-*/preview-authorization.json', HEADLINE_DIGEST)
ZIP_PIN = '1548b1659c2789ebe2c96b6377168eda45ddf1c7e3104390e892307948d16183'
SOURCE = dict(HEADLINE_SOURCE, zip_message='FIXTURE_ZIP_MESSAGE', zip_sha256='fixture-zip', zip_html_sha256='fixture-html', zip_approval_question='FIXTURE_QUESTION', zip_approval='FIXTURE_APPROVAL')

@unittest.skipUnless(LETTER and NUMBERS and PREVIOUS_KIDS and HEADLINE, 'historical records unavailable')
class NumbersZipPreviewTests(unittest.TestCase):
    git = KidsPreviewTests.git

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='numbers-zip-preview-')
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/kids-preview-staging', CANDIDATE)
        self.git('remote', 'set-url', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git')
        self.git('update-ref', 'refs/remotes/origin/main', BASE)
        for name in (CHECKER, TEST):
            (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        pin = hashlib.sha256(json.dumps(SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(ZIP_PIN, pin))
        self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic ZIP checker')
        self.initial = self.git('rev-parse', 'HEAD').strip()
        self.record_path = Path(self.temp.name) / 'synthetic.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'numbers-zip-preview', 'sandbox_id': 'home-hearings-resources', 'source': SOURCE.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': BASE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, headline_file=HEADLINE, headline_digest=HEADLINE_DIGEST,
              letter_file=LETTER, letter_digest=LD, number_file=NUMBERS, number_digest=ND,
              kids_file=PREVIOUS_KIDS, kids_digest=PREVIOUS_KIDS_DIGEST):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = digest_override if digest_override is not None else hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        args = [sys.executable, str(self.repo / CHECKER), '--letter-dates-preview-approval-file', letter_file, '--letter-dates-preview-review-sha256', letter_digest, '--numbers-preview-approval-file', number_file, '--numbers-preview-review-sha256', number_digest, '--kids-preview-approval-file', kids_file, '--kids-preview-review-sha256', kids_digest, '--kids-headline-preview-approval-file', headline_file, '--kids-headline-preview-review-sha256', headline_digest, '--numbers-zip-preview-approval-file', str(self.record_path), '--numbers-zip-preview-review-sha256', digest]
        p = subprocess.run(args + list(extra), env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_candidate_is_preview_only(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('OK FOR PREVIEW ONLY (vote/publication held)', output)
        self.assertIn('six source-link placeholders', output)
        self.assertIn('missing caption tracks', output)
        self.assertIn('two Kids brief', output)
        self.assertIn('three missing videos', output)

    def test_bad_records_and_provenance_fail_closed(self):
        for digest in ('', '0' * 64):
            code, output = self.check(digest_override=digest)
            self.assertNotEqual(code, 0); self.assertIn('record', output)
        for key, value in [('source', dict(SOURCE, zip_approval='WRONG')), ('checkout', '/other'), ('candidate_commit', '0' * 40), ('head_commit', '0' * 40), ('files', []), ('extra', True)]:
            with self.subTest(key=key):
                record = self.record(); record[key] = value
                code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        fake = Path(self.temp.name) / 'corrupt.json'; fake.write_bytes(Path(HEADLINE).read_bytes() + b' '); fake.chmod(0o600)
        code, output = self.check(headline_file=str(fake)); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
        code, output = self.check(headline_file=str(fake), headline_digest=hashlib.sha256(fake.read_bytes()).hexdigest())
        self.assertNotEqual(code, 0); self.assertIn('historical headline record provenance mismatch', output)
        for source, file_arg, digest_arg in [(LETTER, 'letter_file', 'letter_digest'), (NUMBERS, 'number_file', 'number_digest'), (PREVIOUS_KIDS, 'kids_file', 'kids_digest')]:
            with self.subTest(historical=file_arg):
                fake.write_bytes(Path(source).read_bytes() + b' ')
                code, output = self.check(**{file_arg: str(fake)})
                self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
                code, output = self.check(**{file_arg: str(fake), digest_arg: hashlib.sha256(fake.read_bytes()).hexdigest()})
                self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_origin_base_url_and_dirty_index_fail_closed(self):
        code, output = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        p = subprocess.run([sys.executable, str(self.repo / CHECKER), '--base', 'HEAD'], env=ENV, capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0); self.assertIn('Invalid letter dates preview approval', p.stdout)
        self.git('remote', 'set-url', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin or base mismatch', output)
        self.git('remote', 'remove', 'origin'); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        self.git('remote', 'add', 'origin', 'git@github.com:germanespinosa/for-a-brighter-evanston.git'); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        self.check(); digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        snippet = 'import sys; from scripts.sandbox_check import load_kids_preview; load_kids_preview(*sys.argv[1:9], *sys.argv[9:11], True, *sys.argv[11:13], True)'
        common = [sys.executable, '-c', snippet, PREVIOUS_KIDS, PREVIOUS_KIDS_DIGEST, NUMBERS, ND, LETTER, LD, 'origin/main']
        for url, ok in [('https://forabrighterevanston.org/sandbox/home-hearings-resources/', True), ('https://forabrighterevanston.org/sandbox/other/', False)]:
            p = subprocess.run(common + [url, HEADLINE, HEADLINE_DIGEST, str(self.record_path), digest], cwd=self.repo, env=ENV, capture_output=True, text=True)
            self.assertEqual(p.returncode == 0, ok, p.stderr)
            if not ok: self.assertIn('sandbox URL mismatch', p.stderr)
        page = self.repo / 'articles/numbers-that-arent-real/index.html'
        with page.open('ab') as f: f.write(b' ')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('add', str(page.relative_to(self.repo)))
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('reset', '--hard', self.initial)
        for flag, undo in [('--skip-worktree', '--no-skip-worktree'), ('--assume-unchanged', '--no-assume-unchanged')]:
            self.git('update-index', flag, 'data/news.json')
            code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output)
            self.git('update-index', undo, 'data/news.json')
        exclude = Path(self.temp.name) / 'exclude'; exclude.write_text('ignored-fixture\n')
        self.git('config', 'core.excludesFile', str(exclude))
        for name in ('ignored-fixture', 'untracked-fixture'):
            extra = self.repo / name; extra.write_text('x')
            code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()

    def test_unapproved_files_media_and_unsafe_html_fail_closed(self):
        for name, data in [('assets/video/numbers/unexpected.mp4', b'no'), ('docs/extra.md', b'no'), ('assets/video/numbers/Clip_Callahan_Its_a_Tool.mp4', b'corrupt'), ('assets/css/numbers-that-arent-real.css', b'\nbody{color:red}'), ('articles/numbers-that-arent-real/index.html', b'\n<script>alert(1)</script>')]:
            with self.subTest(name=name):
                path = self.repo / name; path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((path.read_bytes() if path.exists() else b'') + data)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unsafe change')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and ZIP tests', output)
                self.git('reset', '--hard', self.initial)
        name = 'assets/video/numbers/Clip_Callahan_Its_a_Tool.mp4'
        (self.repo / name).chmod(0o755); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic executable')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and ZIP tests', output)
        self.git('reset', '--hard', self.initial)
        (self.repo / name).unlink(); (self.repo / name).symlink_to('/etc/hosts')
        self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic symlink')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and ZIP tests', output)

    def test_media_elements_and_generic_safety_still_checked(self):
        from scripts.sandbox_check import zip_video_problem, scoped_css_problem
        page = (ROOT / 'articles/numbers-that-arent-real/index.html').read_text()
        self.assertIsNone(zip_video_problem(page))
        for before, after in [('video controls preload="none"', 'video autoplay controls preload="none"'), ('preload="none"', 'preload="auto"'), ('Clip_Callahan_Its_a_Tool.mp4', 'unapproved.mp4'), ('</video>', '<track src="x"></video>'), ('</video>', '<iframe src="x"></iframe></video>'), ('</video>', '<script>alert(1)</script></video>')]:
            with self.subTest(before=before, after=after):
                self.assertIn(before, page); self.assertIsNotNone(zip_video_problem(page.replace(before, after, 1)))
        self.assertIsNotNone(scoped_css_problem('.numbers-article p{color:red} body{color:red}', '.numbers-article'))
        checker = self.repo / CHECKER
        checker.write_text(checker.read_text().replace('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Video clip: Patrick Callahan", re.I), "test unsafe marker"))\nWARN_PATTERNS = ['))
        self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic generic check')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('adds test unsafe marker', output)

    def test_media_digest_is_independently_checked(self):
        checker = self.repo / CHECKER
        pin = 'b605f791ad233f7ad05376d84e316eb7eb28a8bca9e8ee2207c885d043657757'
        checker.write_text(checker.read_text().replace(pin, '0' * 64))
        self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic media digest probe')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('exact media digest or 5 MB limit mismatch', output)

if __name__ == '__main__': unittest.main()
