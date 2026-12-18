"""
Tests 设置页结构、保存 API 与翻译 API（Flask test client，不联网）
"""

import os
import stat
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from unittest import mock

from flask import Flask

from namer.configuration_utils import field_info, from_str_list_lower
from namer.web import routes as _routes  # noqa: F401  确保包可导入
from namer.web.routes import api as api_routes
from namer.web.routes import web as web_routes
from namer.web.server import GenericWebServer
from namer.web.settings_schema import FIELD_GROUPS, apply_settings, build_settings
from test import utils


def make_app(config):
    template_folder = Path(__file__).resolve().parent.parent / 'src' / 'templates'
    app = Flask(__name__, template_folder=str(template_folder))
    app.jinja_env.globals.update(bool_to_icon=GenericWebServer.bool_to_icon)
    app.jinja_env.filters.update(
        timestamp_to_datetime=GenericWebServer.timestamp_to_datetime,
        seconds_to_format=GenericWebServer.seconds_to_format,
        strftime=GenericWebServer.strftime,
        is_list=GenericWebServer.is_list,
        is_dict=GenericWebServer.is_dict,
        from_list=from_str_list_lower,
    )
    app.jinja_env.add_extension('jinja2.ext.do')
    command_queue = Queue()
    app.register_blueprint(web_routes.get_routes(config, command_queue))
    app.register_blueprint(api_routes.get_routes(config, command_queue))
    return app


class SettingsSchemaTest(unittest.TestCase):
    def test_schema_covers_all_fields_exactly_once(self):
        names = [field[0] for _gid, _title, _desc, fields in FIELD_GROUPS for field in fields]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(field_info.keys()))

    def test_build_settings_masks_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = self._config(Path(tmp))
            groups = build_settings(config)
            flat = {field['name']: field for group in groups for field in group['fields']}
            self.assertEqual(flat['translate_api_key']['value'], '')
            self.assertTrue(flat['translate_api_key']['is_set'])
            self.assertEqual(flat['porndb_token']['value'], '')
            self.assertTrue(flat['porndb_token']['is_set'])
            self.assertEqual(flat['translate_engine']['type'], 'select')
            self.assertIn('openai', [option['value'] for option in flat['translate_engine']['options']])
            self.assertEqual(flat['translate_model']['type'], 'model')

    def _config(self, tmp: Path):
        config = utils.sample_config()
        for name in ('watch', 'work', 'failed', 'dest'):
            (tmp / name).mkdir(parents=True, exist_ok=True)
            setattr(config, f'{name}_dir', tmp / name)
        config.config_file = tmp / 'namer.cfg'
        config.database_path = tmp / 'database'
        config.porndb_token = 'old-token-value'
        config.translate_api_key = 'old-key-value'
        return config


class SettingsApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tmp_path = Path(self.tmp.name)
        self.config = SettingsSchemaTest()._config(self.tmp_path)
        self.app = make_app(self.config)
        self.client = self.app.test_client()

    def test_save_settings_writes_config_and_file(self):
        response = self.client.post('/api/v1/settings', json={
            'translate_mode': 'title_plot',
            'translate_engine': 'google',
            'subtitle_follow': False,
            'min_file_size': '123',
            'subtitle_extensions': 'srt, ass',
            'duplicate_policy': 'skip',
            'image_format': 'png',
            'translate_api_key': '',
            'porndb_token': '',
            'unknown_field_xyz': 'ignored',
        })
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertTrue(data['ok'])
        self.assertIn('已保存', data['message'])
        self.assertEqual(data['ignored'], ['unknown_field_xyz'])
        self.assertNotIn('old-key-value', response.get_data(as_text=True))

        # 共用 config 对象立即生效，敏感字段留空不改
        self.assertEqual(self.config.translate_mode, 'title_plot')
        self.assertEqual(self.config.translate_engine, 'google')
        self.assertFalse(self.config.subtitle_follow)
        self.assertEqual(self.config.min_file_size, 123)
        self.assertEqual(self.config.subtitle_extensions, ['srt', 'ass'])
        self.assertEqual(self.config.duplicate_policy, 'skip')
        self.assertEqual(self.config.image_format, 'png')
        self.assertEqual(self.config.translate_api_key, 'old-key-value')
        self.assertEqual(self.config.porndb_token, 'old-token-value')

        config_file = self.tmp_path / 'namer.cfg'
        self.assertTrue(config_file.is_file())
        text = config_file.read_text(encoding='utf-8')
        self.assertIn('translate_mode', text)
        self.assertIn('title_plot', text)
        self.assertIn('old-key-value', text)
        if os.name != 'nt':
            self.assertEqual(stat.S_IMODE(config_file.stat().st_mode), 0o600)

    def test_save_new_secret(self):
        response = self.client.post('/api/v1/settings', json={'translate_api_key': 'new-key-value'})
        self.assertTrue(response.get_json()['ok'])
        self.assertEqual(self.config.translate_api_key, 'new-key-value')
        self.assertNotIn('new-key-value', response.get_data(as_text=True))
        self.assertIn('new-key-value', (self.tmp_path / 'namer.cfg').read_text(encoding='utf-8'))

    def test_invalid_value_rejects_whole_save(self):
        old_mode = self.config.translate_mode
        response = self.client.post('/api/v1/settings', json={
            'translate_mode': 'bogus',
            'min_file_size': 'not-a-number',
            'subtitle_follow': False,
        })
        self.assertEqual(response.status_code, 400)
        data = response.get_json()
        self.assertFalse(data['ok'])
        self.assertIn('translate_mode', data['errors'])
        self.assertIn('min_file_size', data['errors'])
        # 整单不保存：合法字段也不生效
        self.assertEqual(self.config.translate_mode, old_mode)
        self.assertTrue(self.config.subtitle_follow)

    def test_config_file_fallback_to_env(self):
        env_file = self.tmp_path / 'env' / 'namer.cfg'
        if hasattr(self.config, 'config_file'):
            delattr(self.config, 'config_file')
        with mock.patch.dict(os.environ, {'NAMER_CONFIG': str(env_file)}):
            result = apply_settings(self.config, {'translate_mode': 'title'})
        self.assertTrue(result['ok'], result)
        self.assertTrue(env_file.is_file())
        self.assertEqual(self.config.config_file, env_file)

    def test_write_failure_rolls_back(self):
        blocker = self.tmp_path / 'blocker'
        blocker.write_text('not a dir', encoding='utf-8')
        self.config.config_file = blocker / 'namer.cfg'
        old_mode = self.config.translate_mode
        result = apply_settings(self.config, {'translate_mode': 'title'})
        self.assertFalse(result['ok'])
        self.assertIn('未生效', result['message'])
        self.assertEqual(self.config.translate_mode, old_mode)

    def test_translate_models_endpoint(self):
        with mock.patch.object(api_routes.translate_module, 'list_models', return_value=['glm-5.4', 'glm-5.3-flash']) as list_models:
            response = self.client.post('/api/v1/translate/models', json={'base_url': 'http://example.test/v1', 'api_key': ''})
        data = response.get_json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['models'], ['glm-5.4', 'glm-5.3-flash'])
        # key 为空时传 None，由 translate 层回退到已保存的 key
        args, kwargs = list_models.call_args
        self.assertEqual(args[0], 'http://example.test/v1')
        self.assertIsNone(args[1])
        self.assertIs(kwargs['config'], self.config)

    def test_translate_test_endpoint(self):
        with mock.patch.object(api_routes.translate_module, 'test_connection', return_value=(True, '连接成功')) as test_connection:
            response = self.client.post('/api/v1/translate/test', json={
                'engine': 'openai', 'base_url': 'http://example.test/v1', 'api_key': '', 'model': 'glm-5.4',
            })
        data = response.get_json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['message'], '连接成功')
        _args, kwargs = test_connection.call_args
        self.assertIsNone(kwargs['api_key'])
        self.assertEqual(kwargs['model'], 'glm-5.4')

    def test_settings_page_chinese_and_masked(self):
        with mock.patch.object(web_routes, 'get_user_info', return_value=None):
            response = self.client.get('/settings')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for text in ('lang="zh-CN"', 'Namer Plus', '调用方式', 'OpenAI 兼容 API', '谷歌免费翻译',
                     '刷新列表', '测试连接', '保存设置', '翻译模式', '只翻译简介',
                     'data-field="translate_model"', 'data-field="subtitle_follow"'):
            self.assertIn(text, html)
        self.assertNotIn('old-key-value', html)
        self.assertNotIn('old-token-value', html)

    def test_failed_and_queue_pages_chinese(self):
        with mock.patch.object(web_routes, 'get_user_info', return_value=None):
            failed = self.client.get('/failed').get_data(as_text=True)
            queue = self.client.get('/queue').get_data(as_text=True)
        self.assertIn('未匹配文件', failed)
        self.assertIn('暂无文件', failed)
        self.assertIn('value="Any"', failed)
        self.assertIn('value="Scenes"', failed)
        self.assertIn('搜索关键词', failed)
        self.assertIn('排队中的文件', queue)

    def test_render_search_results_chinese(self):
        response = self.client.post('/api/v1/render', json={
            'template': 'searchResults',
            'data': {'file': 'a.mp4', 'files': []},
            'url': '/failed',
        })
        self.assertIn('未找到结果', response.get_json()['response'])


if __name__ == '__main__':
    unittest.main()
