"""
Defines the api routes of a Flask webserver for namer.
"""

from pathlib import Path
from queue import Queue

from flask import Blueprint, jsonify, render_template, request
from flask.wrappers import Response

from namer import translate as translate_module
from namer.command import make_command_relative_to, move_command_files
from namer.configuration import NamerConfig
from namer.status import STATUS
from namer.web.actions import delete_file, get_failed_files, get_phash_results, get_queue_size, get_queued_files, get_search_results, human_format, read_failed_log_file
from namer.web.settings_schema import apply_settings


def get_routes(config: NamerConfig, command_queue: Queue) -> Blueprint:
    """
    Builds a blueprint for flask with passed in context, the NamerConfig.
    """
    blueprint = Blueprint('api', __name__, url_prefix='/api')

    @blueprint.route('/v1/render', methods=['POST'])
    def render() -> Response:
        data = request.json

        res = False
        if data:
            template: str = data.get('template')
            client_data = data.get('data')

            active_page: str = data.get('url')
            if config.web_root and config.web_root != '':
                active_page = active_page.replace(config.web_root, '') if active_page.startswith(config.web_root) else active_page
            active_page = active_page.lstrip('/')

            template_file = f'render/{template}.html'
            response = render_template(template_file, data=client_data, config=config, active_page=active_page)

            res = {
                'response': response,
            }

        return jsonify(res)

    @blueprint.route('/v1/get_files', methods=['POST'])
    def get_files() -> Response:
        data = get_failed_files(config)
        return jsonify(data)

    @blueprint.route('/v1/get_queued', methods=['POST'])
    def get_queued() -> Response:
        data = get_queued_files(command_queue, config)
        return jsonify(data)

    @blueprint.route('/v1/get_search', methods=['POST'])
    def get_search() -> Response:
        data = request.json

        res = False
        if data:
            page = data['page'] if 'page' in data else 1
            res = get_search_results(data['query'], data['type'], data['file'], config, page=page)

        return jsonify(res)

    @blueprint.route('/v1/get_phash', methods=['POST'])
    def get_phash() -> Response:
        data = request.json

        res = False
        if data:
            res = get_phash_results(data['file'], data['type'], config)

        return jsonify(res)

    @blueprint.route('/v1/get_queue', methods=['POST'])
    def get_queue() -> Response:
        res = get_queue_size(command_queue)
        res = human_format(res)

        return jsonify(res)

    @blueprint.route('/v1/rename', methods=['POST'])
    def rename() -> Response:
        data = request.json

        res = False
        if data:
            res = False
            movie = config.failed_dir / Path(data['file'])
            command = make_command_relative_to(movie, config.failed_dir, config=config, is_auto=False)
            moved_command = move_command_files(command, config.work_dir, is_auto=False)
            if moved_command:
                moved_command.tpdb_id = data['scene_id']
                command_queue.put(moved_command)  # Todo pass selection

        return jsonify(res)

    @blueprint.route('/v1/delete', methods=['POST'])
    def delete() -> Response:
        data = request.json

        res = False
        if data:
            res = delete_file(data['file'], config)

        return jsonify(res)

    @blueprint.route('/v1/read_failed_log', methods=['POST'])
    def read_failed_log() -> Response:
        data = request.json

        res = False
        if data:
            # fmt: off
            res = {
                'file': data['file'],
                'data': read_failed_log_file(data['file'], config)
            }

        return jsonify(res)

    @blueprint.route('/v1/settings', methods=['POST'])
    def save_settings() -> Response:
        """
        保存设置：白名单校验后写回共用的 config 对象与配置文件，立即生效。
        敏感字段（porndb_token/translate_api_key）留空表示不修改。
        """
        data = request.get_json(silent=True)
        if data is None:
            data = request.form.to_dict() if request.form else None
        if not isinstance(data, dict):
            return jsonify({'ok': False, 'message': '保存失败：请求数据格式不正确', 'updated': [], 'ignored': [], 'errors': {}}), 400  # type: ignore

        result = apply_settings(config, data)
        return jsonify(result), 200 if result['ok'] else 400  # type: ignore

    @blueprint.route('/v1/translate/models', methods=['POST'])
    def translate_models() -> Response:
        """
        拉取 OpenAI 兼容接口的模型列表。参数可带未保存的 base_url/api_key，
        api_key 为空时用已保存的。
        """
        data = request.get_json(silent=True) or {}
        base_url = (data.get('base_url') or '').strip() or None
        api_key = (data.get('api_key') or '').strip() or None
        timeout = data.get('timeout')
        try:
            models = translate_module.list_models(base_url, api_key, timeout, config=config)
        except Exception as error:  # noqa: BLE001 - 错误消息已是中文且不含 key
            return jsonify({'ok': False, 'message': str(error), 'models': []})
        return jsonify({'ok': True, 'message': f'已获取 {len(models)} 个模型', 'models': models})

    @blueprint.route('/v1/translate/test', methods=['POST'])
    def translate_test() -> Response:
        """
        测试翻译连接。参数可带未保存的 engine/base_url/api_key/model，
        api_key 为空时用已保存的。
        """
        data = request.get_json(silent=True) or {}
        ok, message = translate_module.test_connection(
            config,
            base_url=(data.get('base_url') or '').strip() or None,
            api_key=(data.get('api_key') or '').strip() or None,
            model=data['model'].strip() if isinstance(data.get('model'), str) else None,
            engine=(data.get('engine') or '').strip() or None,
            timeout=data.get('timeout'),
        )
        return jsonify({'ok': ok, 'message': message})

    def _count_pending(directory) -> int:
        try:
            exts = {str(e).lower().lstrip('.') for e in (config.target_extensions or [])}
            count = 0
            for path in Path(directory).rglob('*'):
                if path.is_file() and (not exts or path.suffix.lower().lstrip('.') in exts):
                    count += 1
            return count
        except Exception:  # noqa: BLE001 - 目录不存在等按 0 计
            return 0

    @blueprint.route('/status', methods=['GET'])
    @blueprint.route('/v1/status', methods=['GET'])
    def status() -> Response:
        """实时处理进度：阶段/当前文件/队列/完成失败数/最近完成。"""
        try:
            queue_pending = command_queue.qsize()
        except Exception:  # noqa: BLE001
            queue_pending = 0
        return jsonify(STATUS.snapshot(
            queue_pending=queue_pending,
            watch_pending=_count_pending(config.watch_dir),
            work_pending=_count_pending(config.work_dir),
        ))

    @blueprint.route('/status/clear', methods=['POST'])
    @blueprint.route('/v1/status/clear', methods=['POST'])
    def status_clear() -> Response:
        """清理最近完成/失败列表与计数，不影响当前任务。"""
        STATUS.clear_history()
        return jsonify({'ok': True})

    @blueprint.route('/healthcheck', methods=['GET'])
    def healthcheck() -> Response:
        # fmt: off
        res = {
            'status': 'OK',
        }

        return jsonify(res)

    return blueprint
