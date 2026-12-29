"""进度状态接口与首页进度区测试（不联网）。"""

import tempfile
import unittest
from pathlib import Path

from namer.status import STATUS
from test.namer_settings_test import make_app
from test import utils


class StatusTest(unittest.TestCase):
    def setUp(self):
        STATUS.reset()

    def tearDown(self):
        STATUS.reset()

    def _client(self, tmp):
        config = utils.sample_config()
        (Path(tmp) / 'watch').mkdir(exist_ok=True)
        (Path(tmp) / 'work').mkdir(exist_ok=True)
        config.watch_dir = Path(tmp) / 'watch'
        config.work_dir = Path(tmp) / 'work'
        return make_app(config).test_client(), config

    def test_idle_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, _ = self._client(tmp)
            data = client.get('/api/status').get_json()
            self.assertFalse(data['busy'])
            self.assertEqual(data['stage'], 'idle')
            self.assertIn('空闲', data['stage_label'])
            self.assertEqual(data['completed'], 0)

    def test_busy_stage_and_finish(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, config = self._client(tmp)
            (config.watch_dir / 'a.mp4').write_bytes(b'x')
            STATUS.set_stage('searching', 'a.mp4')
            data = client.get('/api/status').get_json()
            self.assertTrue(data['busy'])
            self.assertEqual(data['current_file'], 'a.mp4')
            self.assertEqual(data['stage_label'], '查询 ThePornDB')
            self.assertGreater(data['percent'], 0)
            self.assertEqual(data['watch_pending'], 1)
            STATUS.finish(True, 'A (2020).mp4')
            STATUS.finish(False, 'b.mp4', '未匹配到元数据')
            data = client.get('/api/v1/status').get_json()
            self.assertFalse(data['busy'])
            self.assertEqual(data['completed'], 1)
            self.assertEqual(data['failed'], 1)
            self.assertEqual(data['recent'][0]['file'], 'b.mp4')
            self.assertFalse(data['recent'][0]['success'])

    def test_progress_bar_in_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, _ = self._client(tmp)
            html = client.get('/failed').get_data(as_text=True)
            self.assertIn('namer-progress', html)
            self.assertIn('空闲，监控 watch 中', html)
            self.assertIn('./api/status', html)
            self.assertIn('np-clear', html)
            self.assertIn('清理', html)

    def test_clear_history_keeps_current_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            client, _ = self._client(tmp)
            for i in range(7):
                STATUS.finish(True, f'f{i}.mp4')
            STATUS.finish(False, 'bad.mp4', '失败原因')
            STATUS.note_translate_failure('502')
            data = client.get('/api/status').get_json()
            self.assertLessEqual(len(data['recent']), 5)
            STATUS.set_stage('translating', 'cur.mp4')
            resp = client.post('/api/status/clear')
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.get_json()['ok'])
            data = client.get('/api/status').get_json()
            self.assertEqual(data['recent'], [])
            self.assertEqual(data['completed'], 0)
            self.assertEqual(data['failed'], 0)
            self.assertEqual(data['translate_failed'], 0)
            self.assertTrue(data['busy'])
            self.assertEqual(data['current_file'], 'cur.mp4')


class TranslatePromptTest(unittest.TestCase):
    def test_old_default_prompt_upgraded_custom_kept(self):
        from namer.translate import DEFAULT_PROMPT, OLD_DEFAULT_PROMPTS, effective_prompt
        for old in OLD_DEFAULT_PROMPTS:
            self.assertEqual(effective_prompt(old), DEFAULT_PROMPT)
        self.assertEqual(effective_prompt('我的提示词'), '我的提示词')
        self.assertIn('示例', DEFAULT_PROMPT)

    def test_split_chunks_long_text(self):
        from namer.translate import _split_chunks
        text = ' '.join(['This is a sentence.'] * 80)
        chunks = _split_chunks(text)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 720 for c in chunks))
