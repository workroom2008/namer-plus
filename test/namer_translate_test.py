"""
Tests namer.translate（全部 fake，不联网）
"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from namer import translate


class FakeResponse:
    def __init__(self, payload, status_error=None):
        self._payload = payload
        self._status_error = status_error

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self._status_error:
            raise self._status_error


def make_config(tmp_dir, **overrides):
    config = SimpleNamespace(
        translate_mode='plot',
        translate_engine='openai',
        translate_base_url='http://example.test/v1',
        translate_api_key='test-key-123',
        translate_model='glm-5.4',
        translate_prompt='翻译提示词',
        translate_timeout=30,
        translate_retries=2,
        translate_cache=True,
        database_path=Path(tmp_dir) / 'database',
    )
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


def openai_response(content):
    return FakeResponse({'choices': [{'message': {'content': content}}]})


class TranslateTextTest(unittest.TestCase):
    def setUp(self):
        translate.clear_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(translate.clear_cache)

    def test_mode_none_returns_original_without_call(self):
        config = make_config(self.tmp.name, translate_mode='none')
        with mock.patch.object(translate.requests, 'post') as post:
            self.assertEqual(translate.translate_text('Hello', config), 'Hello')
            post.assert_not_called()

    def test_empty_text(self):
        config = make_config(self.tmp.name)
        self.assertEqual(translate.translate_text('', config), '')
        self.assertEqual(translate.translate_text(None, config), '')

    def test_openai_success_request_shape(self):
        config = make_config(self.tmp.name)
        with mock.patch.object(translate.requests, 'post', return_value=openai_response(' 你好 ')) as post:
            self.assertEqual(translate.translate_text('Hello', config), '你好')
        args, kwargs = post.call_args
        self.assertEqual(args[0], 'http://example.test/v1/chat/completions')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer test-key-123')
        self.assertEqual(kwargs['json']['model'], 'glm-5.4')
        self.assertEqual(kwargs['json']['messages'][0], {'role': 'system', 'content': '翻译提示词'})
        self.assertEqual(kwargs['json']['messages'][1], {'role': 'user', 'content': 'Hello'})
        self.assertEqual(kwargs['timeout'], 30.0)

    def test_failure_retries_then_returns_original(self):
        config = make_config(self.tmp.name, translate_retries=2)
        with mock.patch.object(translate.requests, 'post', side_effect=RuntimeError('boom')), \
                mock.patch.object(translate.time, 'sleep'):
            self.assertEqual(translate.translate_text('Hello', config), 'Hello')
            self.assertEqual(translate.requests.post.call_count, 3)

    def test_empty_result_returns_original(self):
        config = make_config(self.tmp.name, translate_retries=0)
        with mock.patch.object(translate.requests, 'post', return_value=openai_response('  ')):
            self.assertEqual(translate.translate_text('Hello', config), 'Hello')

    def test_google_success(self):
        config = make_config(self.tmp.name, translate_engine='google')
        payload = [[['你好，', 'Hello, ', None, None, 3], ['世界', 'world', None, None, 3]], None, 'en']
        with mock.patch.object(translate.requests, 'get', return_value=FakeResponse(payload)) as get:
            self.assertEqual(translate.translate_text('Hello, world', config), '你好，世界')
        _args, kwargs = get.call_args
        self.assertEqual(kwargs['params']['client'], 'gtx')
        self.assertEqual(kwargs['params']['tl'], 'zh-CN')
        self.assertEqual(kwargs['params']['q'], 'Hello, world')

    def test_cache_memory_and_file(self):
        config = make_config(self.tmp.name)
        with mock.patch.object(translate.requests, 'post', return_value=openai_response('你好')) as post:
            self.assertEqual(translate.translate_text('Hello', config), '你好')
            self.assertEqual(translate.translate_text('Hello', config), '你好')
            self.assertEqual(post.call_count, 1)

        cache_file = Path(self.tmp.name) / 'translate_cache.json'
        self.assertTrue(cache_file.is_file())

        # 清掉内存缓存后应命中文件缓存，不再发请求
        translate.clear_cache()
        with mock.patch.object(translate.requests, 'post', return_value=openai_response('不该用到')) as post:
            self.assertEqual(translate.translate_text('Hello', config), '你好')
            post.assert_not_called()

    def test_cache_disabled(self):
        config = make_config(self.tmp.name, translate_cache=False)
        with mock.patch.object(translate.requests, 'post', return_value=openai_response('你好')) as post:
            translate.translate_text('Hello', config)
            translate.translate_text('Hello', config)
            self.assertEqual(post.call_count, 2)
        self.assertFalse((Path(self.tmp.name) / 'translate_cache.json').exists())


class TranslateMetadataTest(unittest.TestCase):
    def setUp(self):
        translate.clear_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(translate.clear_cache)

    def _info(self):
        return SimpleNamespace(name='English Title', description='English plot.')

    def test_plot_mode_only_description(self):
        config = make_config(self.tmp.name, translate_mode='plot')
        info = self._info()
        with mock.patch.object(translate.requests, 'post', return_value=openai_response('中文简介。')):
            result = translate.translate_metadata(info, config)
        self.assertIs(result, info)
        self.assertEqual(info.name, 'English Title')
        self.assertEqual(info.description, '中文简介。')
        self.assertEqual(info.original_description, 'English plot.')

    def test_title_plot_mode(self):
        config = make_config(self.tmp.name, translate_mode='title_plot')
        info = self._info()
        with mock.patch.object(translate.requests, 'post', side_effect=[openai_response('中文标题'), openai_response('中文简介。')]):
            translate.translate_metadata(info, config)
        self.assertEqual(info.name, '中文标题')
        self.assertEqual(info.original_name, 'English Title')
        self.assertEqual(info.description, '中文简介。')
        self.assertEqual(info.original_description, 'English plot.')

    def test_existing_original_not_overwritten(self):
        config = make_config(self.tmp.name, translate_mode='title')
        info = self._info()
        info.original_name = '预先保存的原文'
        with mock.patch.object(translate.requests, 'post', return_value=openai_response('中文标题')):
            translate.translate_metadata(info, config)
        self.assertEqual(info.original_name, '预先保存的原文')

    def test_none_mode_and_failure_keep_original(self):
        info = self._info()
        with mock.patch.object(translate.requests, 'post') as post:
            translate.translate_metadata(info, make_config(self.tmp.name, translate_mode='none'))
            post.assert_not_called()
        self.assertEqual(info.description, 'English plot.')

        config = make_config(self.tmp.name, translate_mode='plot', translate_retries=0)
        with mock.patch.object(translate.requests, 'post', side_effect=RuntimeError('down')):
            translate.translate_metadata(info, config)
        self.assertEqual(info.description, 'English plot.')


class ListModelsAndTestConnectionTest(unittest.TestCase):
    def setUp(self):
        translate.clear_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_list_models(self):
        payload = {'data': [{'id': 'glm-5.4'}, {'id': 'glm-5.3-flash'}, {'id': 'glm-5.4'}]}
        with mock.patch.object(translate.requests, 'get', return_value=FakeResponse(payload)) as get:
            models = translate.list_models('http://example.test/v1/', 'test-key-123', 10)
        self.assertEqual(models, ['glm-5.4', 'glm-5.3-flash'])
        args, kwargs = get.call_args
        self.assertEqual(args[0], 'http://example.test/v1/models')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer test-key-123')

    def test_list_models_failure_hides_key(self):
        with mock.patch.object(translate.requests, 'get', side_effect=RuntimeError('auth failed for test-key-123')):
            with self.assertRaises(RuntimeError) as ctx:
                translate.list_models('http://example.test/v1', 'test-key-123', 10)
        self.assertNotIn('test-key-123', str(ctx.exception))
        self.assertIn('获取模型列表失败', str(ctx.exception))

    def test_connection_openai_success_and_failure(self):
        config = make_config(self.tmp.name)
        with mock.patch.object(translate.requests, 'post', return_value=openai_response('你好，这是一个测试。')):
            ok, message = translate.test_connection(config)
        self.assertTrue(ok)
        self.assertIn('连接成功', message)
        self.assertIn('glm-5.4', message)
        self.assertNotIn('test-key-123', message)

        with mock.patch.object(translate.requests, 'post', side_effect=RuntimeError('bad key test-key-123')):
            ok, message = translate.test_connection(config)
        self.assertFalse(ok)
        self.assertIn('连接失败', message)
        self.assertNotIn('test-key-123', message)

    def test_connection_google_and_models_fallback(self):
        config = make_config(self.tmp.name, translate_engine='google')
        payload = [[['你好', 'Hello', None, None, 3]], None, 'en']
        with mock.patch.object(translate.requests, 'get', return_value=FakeResponse(payload)):
            ok, message = translate.test_connection(config)
        self.assertTrue(ok)
        self.assertIn('谷歌', message)

        config = make_config(self.tmp.name, translate_model='')
        with mock.patch.object(translate.requests, 'get', return_value=FakeResponse({'data': [{'id': 'a'}, {'id': 'b'}]})):
            ok, message = translate.test_connection(config, model='')
        self.assertTrue(ok)
        self.assertIn('2 个模型', message)


if __name__ == '__main__':
    unittest.main()
