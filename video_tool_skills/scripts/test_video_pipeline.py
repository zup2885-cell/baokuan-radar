"""Behavior checks for collection boundaries and preservation of source material."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import crawler_bridge as bridge
import video_pipeline as pipeline


class PipelineTests(unittest.TestCase):
    def args(self, **changes):
        values = dict(url=None, media=None, radar_id=None, crawler_export=None, out=None,
                      crawl=False, crawler_purpose=None, video_ids=[], model='base')
        values.update(changes)
        return SimpleNamespace(**values)

    def test_unknown_purpose_does_not_launch(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(bridge, 'run') as run:
            result, files = bridge.collect(self.args(video_ids=['7610368743600902074']), Path(temp))
            self.assertEqual(result['status'], 'purpose_required')
            self.assertEqual(files, [])
            run.assert_not_called()

    def test_non_video_input_does_not_launch(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(bridge, 'run') as run:
            with self.assertRaises(ValueError):
                bridge.collect(self.args(crawler_purpose='noncommercial-learning',
                                         video_ids=['7610; echo bad']), Path(temp))
            run.assert_not_called()

    def test_successful_process_without_data_is_failure(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(bridge, 'health', return_value={'ready': True}), \
                patch.object(bridge, 'run', return_value=''):
            result, files = bridge.collect(self.args(crawler_purpose='noncommercial-learning',
                                           video_ids=['7610368743600902074']), Path(temp))
            self.assertEqual(result['status'], 'failed')
            self.assertEqual(files, [])

    def test_only_matching_video_ids_count_as_obtained(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            def output(*args, **kwargs):
                (out / 'crawler' / 'content.json').write_text(json.dumps([
                    {'aweme_id': '7610368743600902074', 'desc': 'a'},
                    {'aweme_id': '9999999999999999999', 'desc': 'unrelated'}]))
                return ''
            with patch.object(bridge, 'health', return_value={'ready': True}), patch.object(bridge, 'run', side_effect=output):
                result, _ = bridge.collect(self.args(crawler_purpose='noncommercial-learning',
                    video_ids=['7610368743600902074','7618806377187740937']), out)
            self.assertEqual(result['status'], 'partial')
            self.assertEqual(result['obtained_ids'], ['7610368743600902074'])

    def test_repeated_bundle_preserves_original_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            original = {'human_note': 'keep the corrected source'}
            (out / 'bundle.json').write_text(json.dumps(original))
            with contextlib.redirect_stdout(io.StringIO()):
                pipeline.bundle(self.args(out=str(out)))
            self.assertEqual(json.loads((out / 'bundle.json').read_text()), original)
            self.assertEqual(len(list((out / 'runs').glob('*/bundle.json'))), 1)

    def test_downloaded_media_is_passed_to_whisper(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            media = out / 'selected-video.mp4'
            media.write_bytes(b'test fixture, not a real platform download')
            def whisper(argv, **kwargs):
                self.assertEqual(Path(argv[3]), media)
                target = Path(argv[argv.index('--output_dir') + 1])
                (target / 'selected-video.json').write_text(json.dumps({
                    'text': 'fixture transcript', 'segments': [{'start': 0, 'end': 1, 'text': 'fixture'}]}))
                return ''
            with patch.object(pipeline, 'collect', return_value=({'status': 'obtained'}, [media])), \
                    patch.object(pipeline, 'run', side_effect=whisper), contextlib.redirect_stdout(io.StringIO()):
                pipeline.bundle(self.args(out=str(out), crawl=True, crawler_purpose='noncommercial-learning'))
            result = json.loads((out / 'bundle.json').read_text())
            self.assertEqual(result['stages']['whisper']['status'], 'obtained')
            self.assertEqual(len(result['stages']['whisper']['results']), 1)

    def test_empty_recognition_is_not_a_transcript_success(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            media = out / 'empty.wav'
            media.write_bytes(b'fixture')
            def whisper(argv, **kwargs):
                target = Path(argv[argv.index('--output_dir') + 1])
                (target / 'empty.json').write_text(json.dumps({'text': '', 'segments': []}))
                return ''
            with patch.object(pipeline, 'run', side_effect=whisper), contextlib.redirect_stdout(io.StringIO()):
                pipeline.bundle(self.args(out=str(out), media=str(media)))
            result = json.loads((out / 'bundle.json').read_text())
            self.assertEqual(result['stages']['whisper']['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
