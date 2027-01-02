"""Exercise independent navigation, grounding limits and mandatory media checks."""
import json
from pathlib import Path
import runpy
import tempfile
import unittest

from score_review import apply_focus_limits
from binary_review import aggregate, total_score

ROOT = Path(__file__).resolve().parents[1]
legacy = runpy.run_path(str(ROOT / 'tests/legacy/score.py'))
render = runpy.run_path(str(ROOT / 'environment/materials/render_report.py'))['render']


class LocalEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / 'evidence').mkdir()
        self.clip = dict(evidence_id='E', source_sha256='a'*64, start_s=0, end_s=20,
                         path='evidence/master.wav', preview_path='evidence/video.mp4')
        for key, digest in [('path', 'sha256'), ('preview_path', 'preview_sha256')]:
            path = self.root / self.clip[key]
            path.write_bytes(key.encode())
            self.clip[digest] = legacy['sha'](path)
        self.records = [dict(record_id=f'C{i:02}', source_id='camera', coordinate_frame='camera',
                             time_s=i, interval_s=None) for i in range(1, 18)]
        self.coverage = dict(duration_s=20, source_sha256='a'*64, records=self.records)
        self.rows = [dict(record, report_anchor=record['record_id'], evidence_ids=['E'],
                          evidence_focus=[dict(evidence_id='E', start_s=i-.25, end_s=i+.25)])
                     for i,record in enumerate(self.records,1)]

    def validate(self, transform=None, verify=None):
        (self.root/'evidence_manifest.json').write_text(json.dumps({'evidence':[self.clip]}))
        (self.root/'findings.json').write_text(json.dumps({'findings':self.rows}))
        render(self.root)
        report = self.root/'report.html'
        if transform:
            report.write_text(transform(report.read_text(encoding='utf8')), encoding='utf8')
        return legacy['validate'](self.root, None, self.coverage, {}, verify)[0]

    def test_one_short_window_disables_one_navigation_only(self):
        self.rows[12]['evidence_focus'][0]['start_s'] += .2
        result = self.validate()
        self.assertTrue(result['valid'], result)
        self.assertEqual(sum(row['localized_navigation'] for row in result['localized_navigation']),16)
        self.assertFalse(result['localized_navigation'][12]['covers_required_time'])

    def test_broken_link_is_local_but_escaping_link_is_rejected(self):
        def redirect(path):
            return lambda page:page.replace('href="evidence/video.mp4#', 'href="'+path+'#', 1)
        result = self.validate(redirect('evidence/gone.mp4'))
        self.assertTrue(result['valid'],result)
        self.assertIn('missing_link_target',result['localized_navigation'][0]['issues'])
        self.assertFalse(self.validate(redirect('../outside.mp4'))['valid'])

    def test_no_cited_window_or_unverified_media_fails(self):
        self.assertFalse(self.validate(verify=lambda folder,row:False)['valid'])
        for row in self.rows:
            row['evidence_focus'][0]['start_s'] += .2
        self.assertIn('no_usable_evidence_focus', self.validate()['errors'])

    def test_changed_or_missing_manifest_file_fails(self):
        path = self.root / self.clip['path']
        path.write_bytes(b'unexpected')
        self.assertIn('changed_evidence:E',self.validate()['errors'])
        path.unlink()
        self.assertFalse(self.validate()['valid'])

    def test_two_uncovered_facts_stay_in_denominator_even_if_judge_says_yes(self):
        items = [dict(id=f'06-support-F{i:02}',score_group='grounding',weight=1) for i in range(1,19)]
        items.extend(dict(id=k,score_group=k,weight=1) for k in ('process','browser'))
        checklist = dict(items=items)
        raw = aggregate(checklist, {item['id']:dict(value=True, evidence='fixture') for item in items})
        metrics = dict(unsupported_focus_atoms=['F13','F14'],fact_accuracy=1.)
        scored = apply_focus_limits(checklist,raw,metrics)
        self.assertEqual(raw['groups']['grounding']['awarded'],18)
        self.assertEqual(scored['groups']['grounding']['awarded'],16)
        self.assertAlmostEqual(total_score('06',metrics,scored,dict(navigation=16/17),{}),
                               100-25*2/18-7.5/17)
