"""Full-width preview: only the current record is synthetic, not consent."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from scripts.tests import test_kids_dec10_preview as prior

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = '179dd80a6c1b6c8e95e947f197d5e17721bc1c29'
OLD = '/home/german/.fabian/website-drafts/kids-vulnerable-430d5e/preview-authorization.json'
OLD_DIGEST = 'ea8d0f55f650420f9e1aa4ad0f088963a447364578ce91eb88a455a8ceb7aa2e'
TEST = 'scripts/tests/test_home_fullwidth_preview.py'
SOURCE_PIN = 'b030ba92ce4a0e3f018e4a9aaa801c0a95aafb2d434ba24fb4fbc4340b342e0a'
CHECKER = 'scripts/sandbox_check.py'

class FullwidthPreviewTests(unittest.TestCase):
    git = prior.KidsDec10PreviewTests.git

    def setUp(self):
        prior.KidsDec10PreviewTests.setUp(self)
        self.records.extend(['/home/german/.fabian/website-drafts/kids-dec10-d5bfdb/preview-authorization.json', OLD])
        self.digests.extend(['8c8400b5ab870c63e1e1de0c1b6e86423a9388e0e31602bd97f0c87d34a3bb7d', OLD_DIGEST])
        self.source = json.loads(Path(OLD).read_text())['source']
        self.source.update(fullwidth_actor='FIXTURE_ACTOR', fullwidth_question_actor='FIXTURE_BOT', fullwidth_channel='FIXTURE_CHANNEL', fullwidth_request='FIXTURE_REQUEST', fullwidth_question='FIXTURE_QUESTION', fullwidth_approval='FIXTURE_APPROVAL')
        self.git('checkout', '-qB', 'sandbox/home-hearings-resources', CANDIDATE)
        for name in (CHECKER, TEST):
            (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / CHECKER
        pin = hashlib.sha256(json.dumps(self.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(SOURCE_PIN, pin))
        self.git('add', CHECKER, TEST)
        self.git('commit', '-qm', 'synthetic checker review')
        self.initial = self.git('rev-parse', 'HEAD').strip()

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', prior.prior.BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'home-fullwidth-preview', 'sandbox_id': 'home-hearings-resources', 'source': self.source.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': prior.LIVE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, records=None, digests=None, mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest() if digest_override is None else digest_override
        self.record_path.chmod(mode)
        names = ['letter-dates', 'numbers', 'kids', 'kids-headline', 'numbers-zip', 'numbers-revision', 'kids-graphic', 'enrollment', 'numbers-new-revision', 'numbers-home', 'kids-home-removal', 'mobile', 'kids-refresh', 'kids-dec10', 'kids-vulnerable']
        args = [sys.executable, str(self.repo / CHECKER)]
        for name, path, sha in zip(names, self.records if records is None else records, self.digests if digests is None else digests):
            args += ['--' + name + '-preview-approval-file', path, '--' + name + '-preview-review-sha256', sha]
        args += ['--home-fullwidth-preview-approval-file', str(self.record_path), '--home-fullwidth-preview-review-sha256', digest]
        result = subprocess.run(args + list(extra), cwd=self.repo, env=prior.prior.ENV, capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    def test_exact_preview_passes_with_all_records(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn('BLOCKING (0)', out)
        self.assertIn('OK FOR PREVIEW ONLY', out)

    def test_source_digest_and_private_mode(self):
        code, out = self.check(digest_override='0' * 64); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', out)
        code, out = self.check(mode=0o644); self.assertNotEqual(code, 0); self.assertIn('mode 0600', out)
        record = self.record(); record['source']['fullwidth_approval'] = 'WRONG'
        code, out = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('source', out)

    def test_prior_digest_must_be_original(self):
        bad = Path(self.temp.name) / 'bad.json'; bad.write_bytes(Path(OLD).read_bytes() + b' '); bad.chmod(0o600)
        records = list(self.records); records[-1] = str(bad)
        digests = list(self.digests); digests[-1] = hashlib.sha256(bad.read_bytes()).hexdigest()
        code, out = self.check(records=records, digests=digests); self.assertNotEqual(code, 0); self.assertIn('historical', out)

    def test_unrelated_committed_drift_rejected(self):
        for name in ('assets/css/kids-overlooked.css', 'assets/js/kids-overlooked-graphic.js', 'articles/the-kids-this-plan-overlooks/index.html', 'assets/files/Dewey_Disrupted_and_Displaced_Again_Deck_2026-12-10.pdf', 'assets/css/home-598.css'):
            with self.subTest(name=name):
                p = self.repo / name; p.write_bytes(p.read_bytes() + b'\ndrift')
                self.git('add', name); self.git('commit', '--amend', '-qm', 'drift')
                code, out = self.check(); self.assertNotEqual(code, 0, out)
                self.git('reset', '--hard', self.initial)

    def test_generic_page_security_still_runs(self):
        checker = self.repo / CHECKER
        original = checker.read_text()
        probes = [
            ('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Angelo Spicuzza", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker'),
            ('problem = share_image_problem(fm.get("share_image"), added_files, generic_images)', 'problem = share_image_problem(None if path in KIDS_PAGES else fm.get("share_image"), added_files, generic_images)', 'share_image must be a nonempty local image path'),
        ]
        for before, after, expected in probes:
            with self.subTest(expected=expected):
                self.assertIn(before, original)
                checker.write_text(original.replace(before, after, 1))
                self.git('add', CHECKER); self.git('commit', '--amend', '-qm', 'generic security probe')
                code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, out)

    def test_staged_deletion_is_rejected(self):
        self.git('rm', '-q', 'README.md')
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', out)

    def test_hidden_index_and_untracked(self):
        for flag, undo in (('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')):
            self.git('update-index', flag, 'data/news.json'); code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', out); self.git('update-index', undo, 'data/news.json')
        for name in ('untracked-fixture', '.ignored-fixture'):
            exclude = Path(self.temp.name) / 'exclude'; exclude.write_text('.ignored-fixture\n'); self.git('config', 'core.excludesFile', str(exclude))
            p = self.repo / name; p.write_text('x'); code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', out); p.unlink()

    def test_mode_and_symlink_rejected(self):
        p = self.repo / 'assets/css/home-598.css'
        for kind in ('mode', 'symlink'):
            if kind == 'mode': p.chmod(0o755)
            else: p.unlink(); p.symlink_to('/etc/hosts')
            self.git('add', str(p.relative_to(self.repo))); self.git('commit', '--amend', '-qm', 'drift')
            code, out = self.check(); self.assertNotEqual(code, 0, out)
            self.git('reset', '--hard', self.initial)

    def test_stat_cache_drift_detected(self):
        name = 'README.md'; p = self.repo / name
        self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(p, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', name)
        data = p.read_bytes(); st = p.stat(); p.write_bytes(bytes([data[0] ^ 1]) + data[1:]); os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('tracked working bytes differ', out)

    def test_base_branch_remote_and_merge_rejected(self):
        for extra in (('--base', 'HEAD'), ('--url', 'https://example.invalid/')):
            code, out = self.check(extra=extra); self.assertNotEqual(code, 0, out)
        self.git('checkout', '-qb', 'renamed'); code, out = self.check(); self.assertNotEqual(code, 0, out)
        self.git('checkout', 'sandbox/home-hearings-resources')
        origin = self.git('remote', 'get-url', 'origin').strip()
        self.git('remote', 'set-url', '--add', '--push', 'origin', origin); self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', out)
        self.git('config', '--unset-all', 'remote.origin.pushurl')
        tree = self.git('rev-parse', 'HEAD^{tree}').strip()
        second = self.git('commit-tree', tree, '-p', CANDIDATE, '-m', 'other').strip()
        merge = self.git('commit-tree', tree, '-p', CANDIDATE, '-p', second, '-m', 'merge').strip()
        self.git('reset', '--hard', merge); code, out = self.check(); self.assertNotEqual(code, 0); self.assertIn('sole parents', out)

if __name__ == '__main__': unittest.main()
