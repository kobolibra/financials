import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import run_blind_holdout as rb

PDF = b'%PDF-1.7 fake'
SHA = hashlib.sha256(PDF).hexdigest()


def fetch(url, target, timeout):
    target.write_bytes(PDF)
    return SHA


def runner(command, cwd, capture_output, text):
    assert '--code' not in command and '--name' not in command and '--short' not in command
    root = Path(command[command.index('--work-root') + 1])
    base = root / '000001' / '2025FY'
    base.mkdir(parents=True)
    (base / 'capabilities.json').write_text(json.dumps(
        {'issuer': '000001', 'fiscal_period': '2025FY', 'sector_route': 'securities',
         'publication_route': 'SECTOR_ADAPTER_OR_EVIDENCE_REQUIRED', 'blockers': ['X'],
         'research_route': {'route': 'SECURITIES_RESEARCH_WORKBOOK_ONLY'}}))
    (base / 'analysis-workbook.json').write_text('{}')
    return subprocess.CompletedProcess(command, 0, 'RESEARCH_DOSSIER\n', '')


class BlindHoldout(unittest.TestCase):
    def sample(self, sha=SHA):
        return {'id': 's1', 'url': 'https://example.invalid/a.PDF', 'sha256': sha}

    def test_runs_without_issuer_hints_and_removes_originals(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = rb.run_sample(self.sample(), Path(tmp), python='python', min_free_mb=0, keep=False,
                              timeout=1, fetch=fetch, runner=runner)
            self.assertEqual((r['status'], r['exit_code'], r['sector_route'], r['blockers']), ('RAN', 0, 'securities', ['X']))
            self.assertEqual(r['research_route'], 'SECURITIES_RESEARCH_WORKBOOK_ONLY')
            self.assertFalse(r['issuer_hints_passed'])
            self.assertIn('analysis-workbook.json', r['files'])
            self.assertFalse((Path(tmp) / 's1' / 'filing.pdf').exists())
            self.assertFalse((Path(tmp) / 's1' / 'run').exists())

    def test_sha_mismatch_and_nonempty_folder_are_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = rb.run_sample(self.sample('0' * 64), Path(tmp), python='python', min_free_mb=0, keep=False,
                              timeout=1, fetch=fetch, runner=runner)
            self.assertEqual((r['status'], r['reason']), ('NOT_RUN', 'SHA256_MISMATCH'))
            (Path(tmp) / 's1' / 'note').write_text('x')
            r = rb.run_sample(self.sample(), Path(tmp), python='python', min_free_mb=0, keep=False,
                              timeout=1, fetch=fetch, runner=runner)
            self.assertEqual(r['reason'], 'SAMPLE_FOLDER_NOT_EMPTY')

    def test_disk_floor_and_manifest_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = rb.run_sample(self.sample(), Path(tmp), python='python', min_free_mb=10 ** 9, keep=False,
                              timeout=1, fetch=fetch, runner=runner)
            self.assertTrue(r['reason'].startswith('DISK_BELOW_'))
            path = Path(tmp) / 'm.json'
            path.write_text(json.dumps({'samples': [dict(self.sample(), code='000001')]}))
            with self.assertRaises(SystemExit):
                rb.load_manifest(path)  # issuer hints are not allowed in the manifest
            path.write_text(json.dumps({'samples': [self.sample()]}))
            self.assertEqual(len(rb.load_manifest(path)), 1)
        with self.assertRaises(SystemExit):
            rb.inside_work(Path('/tmp'))


if __name__ == '__main__':
    unittest.main()
