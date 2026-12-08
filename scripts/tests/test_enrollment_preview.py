"""Synthetic enrollment records are fixtures, not authorization."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from scripts.tests import test_kids_graphic_preview as prior

ROOT = Path(__file__).resolve().parents[2]
BASE, ENV, CHECKER = prior.BASE, prior.ENV, prior.CHECKER
TEST = 'scripts/tests/test_enrollment_preview.py'
CANDIDATE = '202169a8e3ddb2bf998194e8e7abe575cf38a870'
KIDS_DIGEST = '9a19d20ce68cf20e27e0454ada918061f414fffc288ad70bf81ecb0593a0721a'
SOURCE_PIN = '89344482e72af3e4a0fd97432715ee1516170fce38f6884dd32825355d0dc784'
SOURCE = dict(prior.SOURCE, enrollment_request='FIXTURE_REQUEST', enrollment_html_sha256='fixture-html', enrollment_approval_question='FIXTURE_QUESTION', enrollment_approval='FIXTURE_APPROVAL')

class EnrollmentPreviewTests(unittest.TestCase):
    git = prior.KidsGraphicPreviewTests.git

    def setUp(self):
        previous = prior.previous; earlier = previous.earlier
        self.records = [earlier.LETTER, earlier.NUMBERS, earlier.PREVIOUS_KIDS, earlier.HEADLINE,
            earlier.historical_record('numbers-zip-*/preview-authorization.json', previous.ZIP_DIGEST),
            earlier.historical_record('numbers-adjustment-*/preview-authorization.json', prior.REVISION_DIGEST),
            earlier.historical_record('kids-revised-*/preview-authorization.json', KIDS_DIGEST)]
        self.digests = [earlier.LD, earlier.ND, earlier.PREVIOUS_KIDS_DIGEST, earlier.HEADLINE_DIGEST, previous.ZIP_DIGEST, prior.REVISION_DIGEST, KIDS_DIGEST]
        if not all(self.records): self.fail('Historical records unavailable; no test skipped')
        self.temp = tempfile.TemporaryDirectory(prefix='enrollment-preview-'); self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / 'repo'
        subprocess.run(['git', 'clone', '-q', '--no-hardlinks', '--no-checkout', str(ROOT), str(self.repo)], check=True, env=ENV, capture_output=True)
        self.git('checkout', '-qB', 'sandbox/kids-preview-staging', CANDIDATE)
        self.git('remote', 'set-url', 'origin', previous.ORIGIN); self.git('update-ref', 'refs/remotes/origin/main', BASE)
        for name in (CHECKER, TEST): (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        pin = hashlib.sha256(json.dumps(SOURCE, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(SOURCE_PIN, pin))
        self.git('add', CHECKER, TEST); self.git('commit', '-qm', 'synthetic enrollment checker')
        self.initial = self.git('rev-parse', 'HEAD').strip(); self.record_path = Path(self.temp.name) / 'synthetic.json'

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'enrollment-preview', 'sandbox_id': 'home-hearings-resources', 'source': SOURCE.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': BASE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, records=None, digests=None):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        sha = hashlib.sha256(self.record_path.read_bytes()).hexdigest() if digest_override is None else digest_override
        args = [sys.executable, str(self.repo / CHECKER)]
        names = ['letter-dates', 'numbers', 'kids', 'kids-headline', 'numbers-zip', 'numbers-revision', 'kids-graphic']
        for name, path, digest in zip(names, self.records if records is None else records, self.digests if digests is None else digests):
            args += ['--' + name + '-preview-approval-file', path, '--' + name + '-preview-review-sha256', digest]
        args += ['--enrollment-preview-approval-file', str(self.record_path), '--enrollment-preview-review-sha256', sha]
        p = subprocess.run(args + list(extra), env=ENV, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def test_exact_record_and_generic_share_card_are_preview_only(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('BLOCKING (0)', output)
        self.assertIn('OK FOR PREVIEW ONLY (vote/publication held)', output)
        self.assertIn('articles/yes-enrollment-is-down/index.html: include the sharing card in review', output)
        self.assertIn('Enrollment', output)
        self.assertIn('missing caption tracks', output)

    def test_invalid_new_and_historical_records_are_rejected(self):
        for digest in ('', '0' * 64):
            code, output = self.check(digest_override=digest); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        for key, value in [('source', {}), ('source', dict(SOURCE, enrollment_approval='WRONG')), ('checkout', '/wrong'), ('base_commit', '0' * 40), ('candidate_commit', '0' * 40), ('head_commit', '0' * 40), ('files', []), ('extra', True)]:
            with self.subTest(key=key, value=value):
                record = self.record(); record[key] = value
                code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('Invalid letter dates preview approval', output)
        fake = Path(self.temp.name) / 'corrupt.json'
        for i, original in enumerate(self.records):
            with self.subTest(historical=i):
                fake.write_bytes(Path(original).read_bytes() + b' '); fake.chmod(0o600)
                files = list(self.records); files[i] = str(fake)
                code, output = self.check(records=files); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
                digests = list(self.digests); digests[i] = hashlib.sha256(fake.read_bytes()).hexdigest()
                code, output = self.check(records=files, digests=digests); self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_base_origin_url_and_index_are_fail_closed(self):
        code, output = self.check(extra=('--base', 'HEAD')); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', '-qb', 'sandbox/renamed')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'sandbox/kids-preview-staging')
        self.git('remote', 'set-url', '--add', '--push', 'origin', prior.previous.ORIGIN)
        self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('config', '--unset-all', 'remote.origin.pushurl')
        self.git('remote', 'set-url', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('remote', 'set-url', 'origin', prior.previous.ORIGIN)
        self.check(); digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest()
        snippet = 'import sys; from scripts.sandbox_check import load_kids_preview; a=sys.argv[1:]; load_kids_preview(*a[:8], *a[8:10], True, *a[10:12], True, *a[12:14], True, *a[14:16], True, *a[16:18], True)'
        letter, numbers, kids, headline, oldzip, revision, graphic = self.records
        common = [sys.executable, '-c', snippet, kids, self.digests[2], numbers, self.digests[1], letter, self.digests[0], 'origin/main']
        for url, ok in [('https://forabrighterevanston.org/sandbox/home-hearings-resources/', True), ('https://forabrighterevanston.org/sandbox/other/', False)]:
            p = subprocess.run(common + [url, headline, self.digests[3], oldzip, self.digests[4], revision, self.digests[5], graphic, self.digests[6], str(self.record_path), digest], cwd=self.repo, env=ENV, capture_output=True, text=True)
            self.assertEqual(p.returncode == 0, ok, p.stderr)
            if not ok: self.assertIn('sandbox URL mismatch', p.stderr)
        page = 'articles/yes-enrollment-is-down/index.html'
        with (self.repo / page).open('ab') as f: f.write(b' ')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('add', page); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('reset', '--hard', self.initial)
        for flag, undo in [('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')]:
            self.git('update-index', flag, 'data/news.json')
            code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output)
            self.git('update-index', undo, 'data/news.json')
        exclude = Path(self.temp.name) / 'exclude'; exclude.write_text('ignored-fixture\n'); self.git('config', 'core.excludesFile', str(exclude))
        for name in ('ignored-fixture', 'untracked-fixture'):
            extra = self.repo / name; extra.write_text('x')
            code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); extra.unlink()

    def test_trusted_index_and_second_parent_are_rejected(self):
        name = 'README.md'; path = self.repo / name
        self.assertNotIn(name, {item['path'] for item in self.record()['files']})
        self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', name)
        original = path.read_bytes(); st = path.stat(); path.write_bytes(bytes([original[0] ^ 1]) + original[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('tracked working bytes differ', output)
        path.write_bytes(original); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        tree = self.git('rev-parse', 'HEAD^{tree}').strip(); alt_tree = self.git('rev-parse', CANDIDATE + '^{tree}').strip()
        second = self.git('commit-tree', alt_tree, '-p', CANDIDATE, '-m', 'synthetic second parent').strip()
        merge = self.git('commit-tree', tree, '-p', CANDIDATE, '-p', second, '-m', 'synthetic merge').strip()
        self.git('reset', '--hard', merge)
        self.assertEqual(self.git('rev-list', '--parents', '-n', '1', 'HEAD').split(), [merge, CANDIDATE, second])
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('exact sole parents', output)

    def test_extra_paths_css_script_href_and_modes_are_rejected(self):
        for name, addition in [('assets/css/enrollment-article.css', b'\nbody{color:red}'), ('assets/js/enrollment-article.js', b'\nfetch("https://invalid.example")'), ('analysis/index.html', b'\n<a href="javascript:alert(1)">bad</a>'), ('articles/yes-enrollment-is-down/index.html', b'\n<script>alert(1)</script>'), ('assets/img/enrollment/extra.jpg', b'not allowed'), ('docs/extra.md', b'not allowed')]:
            with self.subTest(name=name):
                p = self.repo / name; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes((p.read_bytes() if p.exists() else b'') + addition)
                self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic unauthorized change')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Enrollment tests', output)
                self.git('reset', '--hard', self.initial)
        name = 'assets/js/enrollment-article.js'
        (self.repo / name).chmod(0o755); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic executable')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Enrollment tests', output)
        self.git('reset', '--hard', self.initial)
        (self.repo / name).unlink(); (self.repo / name).symlink_to('/etc/hosts'); self.git('add', name); self.git('commit', '--amend', '-qm', 'synthetic symlink')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Enrollment tests', output)

    def test_scoped_css_and_generic_html_safety_remain_active(self):
        from scripts.sandbox_check import scoped_css_problem
        self.assertIsNotNone(scoped_css_problem('.enrollment-article p{color:red} body{color:red}', '.enrollment-article'))
        checker = self.repo / CHECKER; original = checker.read_text()
        probes = [('05651d55ec01b21cdd65801741846ff63e82701d7c0e4ba7d75f3ba79d7fe090', '0' * 64, 'exact Enrollment asset size or digest mismatch'),
                  ('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Yes, enrollment is down", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker')]
        for old, new, expected in probes:
            with self.subTest(expected=expected):
                checker.write_text(original.replace(old, new, 1)); self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic safety probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, output)

    def test_generic_share_card_check_is_not_waived(self):
        from scripts.sandbox_check import share_image_problem
        card = '/assets/img/share-enrollment-draft.jpg'
        added = {'assets/img/share-enrollment-draft.jpg'}
        self.assertIsNone(share_image_problem(card, added, set()))
        self.assertIn('nonempty', share_image_problem(None, added, set()) or '')
        self.assertIn('page-specific', share_image_problem(card, added, {card}) or '')
        self.assertIn('added', share_image_problem(card, set(), set()) or '')
        self.assertIn('safe', share_image_problem('https://example.invalid/image.jpg', added, set()) or '')
        checker = self.repo / CHECKER; original = checker.read_text()
        token = 'problem = share_image_problem(fm.get("share_image"), added_files, generic_images)'
        replacement = 'problem = share_image_problem(None if path == ENROLLMENT_PAGE else fm.get("share_image"), added_files, generic_images)'
        self.assertIn(token, original)
        checker.write_text(original.replace(token, replacement, 1)); self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic generic share-card probe')
        code, output = self.check(); self.assertNotEqual(code, 0)
        self.assertIn('share_image must be a nonempty local image path', output)
        checker.write_text(original.replace('791b31d0a78db6348114e00da73d169579490dcdf6c3fbd0ba3dc9825a923ed6', '0' * 64, 1))
        self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'synthetic card byte probe')
        code, output = self.check(); self.assertNotEqual(code, 0)
        self.assertIn('share-enrollment-draft.jpg: exact Enrollment asset size or digest mismatch', output)

if __name__ == '__main__': unittest.main()
