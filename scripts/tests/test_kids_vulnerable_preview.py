"""Candidate-bound bilingual preview; synthetic current provenance only."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from scripts.tests import test_kids_dec10_preview as prior

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE = '430d5e40a3f8a1f9b59f4bb83fc97070e1defdd5'
OLD_RECORD = '/home/german/.fabian/website-drafts/kids-dec10-d5bfdb/preview-authorization.json'
OLD_DIGEST = '8c8400b5ab870c63e1e1de0c1b6e86423a9388e0e31602bd97f0c87d34a3bb7d'
SOURCE_PIN = 'ff3b9880aa224a145eb1e36505c2168d80e7674ca3b1258646e498e15e50e4cb'
TEST = 'scripts/tests/test_kids_vulnerable_preview.py'

class VulnerablePreviewTests(unittest.TestCase):
    git = prior.KidsDec10PreviewTests.git

    def setUp(self):
        prior.KidsDec10PreviewTests.setUp(self)
        self.records.append(OLD_RECORD)
        self.digests.append(OLD_DIGEST)
        self.source = json.loads(Path(OLD_RECORD).read_text())['source']
        self.source.update(vulnerable_actor='FIXTURE_ACTOR', vulnerable_question_actor='FIXTURE_BOT', vulnerable_channel='FIXTURE_CHANNEL', vulnerable_request='FIXTURE_REQUEST', vulnerable_question='FIXTURE_QUESTION', vulnerable_approval='FIXTURE_APPROVAL')
        self.git('checkout', '-qB', 'kids-vulnerable-bilingual', CANDIDATE)
        for name in (prior.prior.CHECKER, TEST):
            (self.repo / name).write_bytes((ROOT / name).read_bytes())
        checker = self.repo / prior.prior.CHECKER
        pin = hashlib.sha256(json.dumps(self.source, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        checker.write_text(checker.read_text().replace(SOURCE_PIN, pin))
        self.git('add', prior.prior.CHECKER, TEST)
        self.git('commit', '-qm', 'synthetic checker review')
        self.initial = self.git('rev-parse', 'HEAD').strip()

    def record(self):
        paths = self.git('diff', '--no-renames', '--name-only', prior.prior.BASE + '...HEAD').splitlines()
        return {'version': 1, 'purpose': 'kids-vulnerable-preview', 'sandbox_id': 'home-hearings-resources', 'source': self.source.copy(), 'checkout': str(self.repo.resolve()), 'base_commit': prior.LIVE, 'candidate_commit': CANDIDATE, 'head_commit': self.git('rev-parse', 'HEAD').strip(), 'files': [{'path': p, 'sha256': hashlib.sha256((self.repo / p).read_bytes()).hexdigest()} for p in paths]}

    def check(self, record=None, extra=(), digest_override=None, records=None, digests=None, mode=0o600):
        self.record_path.write_text(json.dumps(self.record() if record is None else record)); self.record_path.chmod(0o600)
        digest = hashlib.sha256(self.record_path.read_bytes()).hexdigest() if digest_override is None else digest_override
        self.record_path.chmod(mode)
        names = ['letter-dates', 'numbers', 'kids', 'kids-headline', 'numbers-zip', 'numbers-revision', 'kids-graphic', 'enrollment', 'numbers-new-revision', 'numbers-home', 'kids-home-removal', 'mobile', 'kids-refresh', 'kids-dec10']
        args = [sys.executable, str(self.repo / prior.prior.CHECKER)]
        for name, path, sha in zip(names, self.records if records is None else records, self.digests if digests is None else digests):
            args += ['--' + name + '-preview-approval-file', path, '--' + name + '-preview-review-sha256', sha]
        args += ['--kids-vulnerable-preview-approval-file', str(self.record_path), '--kids-vulnerable-preview-review-sha256', digest]
        result = subprocess.run(args + list(extra), cwd=self.repo, env=prior.prior.ENV, capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    def test_exact_candidate_all_historical_records(self):
        code, output = self.check()
        self.assertEqual(code, 0, output)
        self.assertIn('BLOCKING (0)', output)
        self.assertIn('OK FOR PREVIEW ONLY', output)
        self.assertIn('high-need', output)

    def test_base_remote_branch_and_url_are_fixed(self):
        for extra in (('--base', 'HEAD'), ('--url', 'https://example.invalid/')):
            code, output = self.check(extra=extra)
            self.assertNotEqual(code, 0, output)
        self.git('checkout', '-qb', 'renamed')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('base, branch or HEAD mismatch', output)
        self.git('checkout', 'kids-vulnerable-bilingual')
        origin = self.git('remote', 'get-url', 'origin').strip()
        self.git('remote', 'set-url', '--add', '--push', 'origin', origin)
        self.git('remote', 'set-url', '--add', '--push', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('config', '--unset-all', 'remote.origin.pushurl')
        self.git('remote', 'set-url', 'origin', 'https://invalid.example/')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin fetch or push URL mismatch', output)
        self.git('remote', 'set-url', 'origin', origin)
        self.git('update-ref', 'refs/remotes/origin/main', prior.prior.LIVE_BASE)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('origin or base mismatch', output)

    def test_record_digest_source_and_permissions(self):
        code, output = self.check(digest_override='0' * 64); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
        code, output = self.check(mode=0o644); self.assertNotEqual(code, 0); self.assertIn('mode 0600', output)
        record = self.record(); record['source']['vulnerable_approval'] = 'WRONG'
        code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('source, checkout, base, branch or HEAD mismatch', output)

    def test_historical_record_tampering(self):
        for i in (0, 13):
            with self.subTest(record=i):
                bad = Path(self.temp.name) / 'bad.json'; bad.write_bytes(Path(self.records[i]).read_bytes() + b' '); bad.chmod(0o600)
                records = list(self.records); records[i] = str(bad)
                code, output = self.check(records=records); self.assertNotEqual(code, 0); self.assertIn('record digest mismatch', output)
                digests = list(self.digests); digests[i] = hashlib.sha256(bad.read_bytes()).hexdigest()
                code, output = self.check(records=records, digests=digests); self.assertNotEqual(code, 0); self.assertIn('historical', output)

    def test_unrelated_changes_and_pdf_are_rejected(self):
        for name in ('assets/css/kids-overlooked.css', 'articles/the-kids-this-plan-overlooks/index.html', 'assets/files/Dewey_Disrupted_and_Displaced_Again_Deck_2026-12-10.pdf', 'assets/js/kids-overlooked-graphic.js'):
            with self.subTest(path=name):
                path = self.repo / name; path.write_bytes(path.read_bytes() + b'\nmalicious drift')
                self.git('add', name); self.git('commit', '--amend', '-qm', 'unauthorized drift')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids vulnerable tests', output)
                self.git('reset', '--hard', self.initial)

    def test_added_javascript_in_forged_candidate_is_rejected(self):
        self.git('reset', '--hard', CANDIDATE)
        name = 'assets/js/kids-overlooked-graphic.js'; path = self.repo / name
        path.write_bytes(path.read_bytes() + b'\nalert(1);\n')
        self.git('add', name); self.git('commit', '--amend', '-qm', 'forged candidate')
        forged = self.git('rev-parse', 'HEAD').strip(); tree = self.git('rev-parse', 'HEAD^{tree}').strip()
        for name in (prior.prior.CHECKER, TEST):
            data = subprocess.check_output(['git', '-C', str(self.repo), 'show', self.initial + ':' + name])
            (self.repo / name).write_bytes(data)
        checker = self.repo / prior.prior.CHECKER
        checker.write_text(checker.read_text().replace(CANDIDATE, forged).replace('5b906b9c615874780fb6064bbebce2c8d747b980', tree))
        self.git('add', prior.prior.CHECKER, TEST); self.git('commit', '-qm', 'synthetic forged review')
        record = self.record(); record['candidate_commit'] = forged
        code, output = self.check(record=record); self.assertNotEqual(code, 0); self.assertIn('script must change only the two approved labels', output)

    def test_hidden_flags_ignored_untracked_and_modes(self):
        for flag, undo in (('--assume-unchanged', '--no-assume-unchanged'), ('--skip-worktree', '--no-skip-worktree')):
            self.git('update-index', flag, 'data/news.json'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('hidden index flags', output); self.git('update-index', undo, 'data/news.json')
        exclude = Path(self.temp.name) / 'exclude'; exclude.write_text('ignored-fixture\n'); self.git('config', 'core.excludesFile', str(exclude))
        for name in ('ignored-fixture', 'untracked-fixture'):
            path = self.repo / name; path.write_text('x'); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output); path.unlink()
        name = 'assets/css/kids-home-box.css'; path = self.repo / name
        path.chmod(0o755); self.git('add', name); self.git('commit', '--amend', '-qm', 'mode drift')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids vulnerable tests', output)
        self.git('reset', '--hard', self.initial)
        path.unlink(); path.symlink_to('/etc/hosts'); self.git('add', name); self.git('commit', '--amend', '-qm', 'symlink drift')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('only checker and Kids vulnerable tests', output)

    def test_stat_cache_staged_bytes_and_merge(self):
        name = 'README.md'; path = self.repo / name
        self.git('config', 'core.trustctime', 'false'); self.git('config', 'core.checkStat', 'minimal')
        os.utime(path, ns=(1600000000000000000, 1600000000000000000)); self.git('update-index', '--refresh', '--', name)
        original = path.read_bytes(); st = path.stat(); path.write_bytes(bytes([original[0] ^ 1]) + original[1:]); os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(self.git('status', '--porcelain=v1'), '')
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('tracked working bytes differ', output)
        path.write_bytes(original + b' '); self.git('add', name)
        code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('clean checkout', output)
        self.git('reset', '--hard', self.initial)
        tree = self.git('rev-parse', 'HEAD^{tree}').strip(); alt = self.git('rev-parse', CANDIDATE + '^{tree}').strip()
        second = self.git('commit-tree', alt, '-p', CANDIDATE, '-m', 'other').strip()
        merge = self.git('commit-tree', tree, '-p', CANDIDATE, '-p', second, '-m', 'merge').strip()
        self.git('reset', '--hard', merge); code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn('exact sole parents', output)

    def test_generic_page_security_guards_still_run(self):
        checker = self.repo / prior.prior.CHECKER; original = checker.read_text()
        probes = [('WARN_PATTERNS = [', 'UNSAFE.append((re.compile(r"Angelo Spicuzza", re.I), "test unsafe marker"))\nWARN_PATTERNS = [', 'adds test unsafe marker'),
                  ('problem = share_image_problem(fm.get("share_image"), added_files, generic_images)', 'problem = share_image_problem(None if path in KIDS_PAGES else fm.get("share_image"), added_files, generic_images)', 'share_image must be a nonempty local image path')]
        for before, after, expected in probes:
            with self.subTest(expected=expected):
                self.assertIn(before, original); checker.write_text(original.replace(before, after, 1)); self.git('add', prior.prior.CHECKER); self.git('commit', '--amend', '-qm', 'generic safety probe')
                code, output = self.check(); self.assertNotEqual(code, 0); self.assertIn(expected, output)

if __name__ == '__main__': unittest.main()
