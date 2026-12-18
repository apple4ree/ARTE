"""Focused collector tests using temporary research artifacts, never real runs."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('collector', Path(__file__).with_name('collect.py'))
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run = self.root/'framework/Experiments/test_20261024T000000Z'
        self.run.mkdir(parents=True)
        self.state = self.root/'state'
        self.state.mkdir()
        self.dist = self.root/'dist'
        self.public = self.root/'public'
        for name, value in [('REPO', self.root), ('STATE', self.state), ('DIST', self.dist), ('PUBLIC', self.public)]:
            p = patch.object(c, name, value)
            p.start()
            self.addCleanup(p.stop)
        c.save(self.run/'00_research_context.json', {})
        c.save(self.run/'status.json', {'state':'FINAL_RUNNING'})

    def complete_run(self):
        ledger = self.run/'ledger.parquet'
        ledger.write_bytes(b'fixture')
        summary = {'state':'BACKTEST_COMPLETE', 'metrics':{'portfolio':{'artifacts':{'ledger':str(ledger)}}}}
        c.save(self.run/'04_frozen_strategies.json', {'units':{'one':{'discovery_summary':summary}}})
        for stage in ['05_validation', '06_final']:
            c.save(self.run/stage/'units/one/summary.json', summary)
        c.save(self.run/'03_refinement/refinement_artifact.json', {})
        c.save(self.run/'universe.json', {})
        return ledger

    def test_status_ignores_stale_pid_and_exposes_no_process_arguments(self):
        c.save(self.run/'status.json', {'state':'REFINEMENT_RUNNING','pid':1234})
        with patch.object(c.Path, 'home', return_value=self.root), patch.object(c.Path, 'read_bytes') as proc:
            proc.return_value = b'python\0unrelated\0'
            self.assertEqual(c.server_status()['active'], [])
            proc.return_value = b'python\0' + bytes(self.run) + b'\0sensitive\0'
            status = c.server_status()
            self.assertEqual(status['active'], [{'id':self.run.name,'state':'REFINEMENT_RUNNING'}])
            self.assertNotIn('sensitive', str(status))

    def test_repeated_evidence_does_not_duplicate_graph_patterns(self):
        from framework.showroom.export_run import research_summary
        link = {'source':'round', 'relation':'found', 'target':'pattern'}
        c.save(self.run/'research_graph.json', {
            'nodes':[
                {'id':'round','kind':'market_observation','data':{'round':1, 'plan':{}}},
                {'id':'pattern','kind':'market_pattern','data':{'pattern_id':'R1P1'}}],
            'edges':[{**link,'evidence_event':i} for i in range(2)]})
        result = research_summary(self.run, [])
        self.assertEqual([p['pattern_id'] for p in result['patterns']], ['R1P1'])

    def test_waits_for_real_stage_files(self):
        entry, fingerprint = c.inspect_run(self.run)
        self.assertIsNone(fingerprint)
        self.assertEqual(entry['collectionState'], 'WAITING_FOR_FROZEN_STRATEGIES')
        self.complete_run()
        (self.run/'06_final/units/one/summary.json').unlink()
        entry, fingerprint = c.inspect_run(self.run)
        self.assertIsNone(fingerprint)
        self.assertEqual(entry['completedStages'], 2)

    def test_named_krx_research_run_without_universe(self):
        self.complete_run()
        (self.run/'universe.json').unlink()
        c.save(self.run/'00_research_context.json', {'market': {'market_id': 'KRX'}})
        c.save(self.run/'research_run.json', {'created_at': '2026-12-17T12:34:56+00:00'})
        self.assertIsNone(c.inspect_run(self.run)[1])
        c.save(self.run/'research_graph.json', {})
        self.assertIsNotNone(c.inspect_run(self.run)[1])
        named = self.run.rename(self.run.with_name("arte-v02-demo"))
        self.assertEqual(c.run_time(named), '20261217T123456Z')

    def test_fingerprint_tracks_artifacts_not_status_only(self):
        ledger = self.complete_run()
        first = c.inspect_run(self.run)[1]
        c.save(self.run/'status.json', {'state':'OOS2_COMPLETE'})
        self.assertEqual(first, c.inspect_run(self.run)[1])
        ledger.write_bytes(b'updated fixture')
        self.assertNotEqual(first, c.inspect_run(self.run)[1])

    def test_unchanged_skips_export_and_preserves_history(self):
        self.complete_run()
        fingerprint = c.inspect_run(self.run)[1]
        target = self.public/'data/runs'/self.run.name/fingerprint
        c.save(target/'index.json', {'exportedAt':'old', 'roundsCompleted':2, 'nodes':[]})
        c.save(self.dist/'data/catalog.json', {'runs':[{'id':'removed_run', 'available':True, 'snapshot':'old.json'}]})
        with patch.object(c, 'add_note'), patch.object(c.subprocess, 'run') as export:
            result = c.collect()
            export.assert_not_called()
        new = next(r for r in result['runs'] if r['id']==self.run.name)
        self.assertTrue(new['available'])
        old = next(r for r in result['runs'] if r['id']=='removed_run')
        self.assertTrue(old['stale'])

    def test_first_publish_then_reuse(self):
        self.complete_run()
        def export(args, **kwargs):
            work = Path(args[args.index('--output')+1])
            c.save(work/'index.json', {'exportedAt':'fixture', 'roundsCompleted':2, 'nodes':[]})
            (work/'payload.json').write_text('{}')
        with patch.object(c, 'add_note'), patch.object(c.subprocess, 'run', side_effect=export) as runner:
            first = c.collect()
            second = c.collect()
            self.assertEqual(runner.call_count, 1)
        row = first['runs'][0]
        self.assertTrue((self.public/row['snapshot']).exists())
        self.assertTrue((self.dist/row['snapshot']).exists())
        self.assertEqual(row['snapshot'], second['runs'][0]['snapshot'])
        self.assertEqual(c.read(self.public/'data/catalog.json')['runs'][0]['snapshot'], row['snapshot'])

    def test_export_failure_keeps_previous_snapshot(self):
        self.complete_run()
        c.save(self.dist/'data/catalog.json', {'runs':[{'id':self.run.name, 'available':True, 'snapshot':'old.json', 'strategies':1}]})
        with patch.object(c.subprocess, 'run', side_effect=c.subprocess.CalledProcessError(1, 'export')):
            result = c.collect()
        row = result['runs'][0]
        self.assertEqual(row['snapshot'], 'old.json')
        self.assertTrue(row['stale'])
        self.assertEqual(row['collectionState'], 'EXPORT_FAILED')

    def test_source_change_before_publish_is_not_committed(self):
        self.complete_run()
        real = c.inspect_run
        count = 0
        def inspect(run):
            nonlocal count
            count += 1
            entry, signature = real(run)
            return entry, signature if count==1 else 'changed'
        with patch.object(c, 'inspect_run', side_effect=inspect), patch.object(c.subprocess, 'run'):
            result = c.collect()
        self.assertFalse(result['runs'][0]['available'])
        self.assertFalse(list(self.public.glob('data/runs/*/*/index.json')))

    def test_sdk_timeout_does_not_block_collection(self):
        self.complete_run()
        fingerprint = c.inspect_run(self.run)[1]
        c.save(self.public/'data/runs'/self.run.name/fingerprint/'index.json',
               {'exportedAt':'old', 'roundsCompleted':2, 'nodes':[]})
        with patch.object(c.subprocess, 'run', side_effect=c.subprocess.TimeoutExpired('sdk', 180)):
            result = c.collect()
        self.assertTrue(result['runs'][0]['available'])
        self.assertEqual(result['runs'][0]['sdkState'], 'UNAVAILABLE')


if __name__ == '__main__':
    unittest.main()
