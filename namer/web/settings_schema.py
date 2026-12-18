"""
设置页结构与保存逻辑。

- FIELD_GROUPS：分组 + 中文标签 + 说明 + 控件类型/枚举选项，覆盖
  configuration_utils.field_info 的全部字段（有测试保证不漏不重）。
- build_settings(config)：给模板的数据，敏感字段只传是否已设置，绝不传明文。
- apply_settings(config, data)：白名单校验 + 类型转换（复用
  configuration_utils 的 converters）+ 写回 config 对象与配置文件。
  config 是 watchdog 共用的同一实例，保存后立即生效；写文件失败会回滚内存值。
"""

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SENSITIVE_FIELDS = {'porndb_token', 'translate_api_key'}

TRANSLATE_MODE_OPTIONS = [
    ('none', '不翻译'),
    ('title', '只翻译标题'),
    ('plot', '只翻译简介'),
    ('title_plot', '标题和简介'),
]
TRANSLATE_ENGINE_OPTIONS = [
    ('openai', 'OpenAI 兼容 API'),
    ('google', '谷歌免费翻译'),
]
DUPLICATE_POLICY_OPTIONS = [
    ('skip', '跳过（进失败列表，不覆盖不删除）'),
]
IMAGE_FORMAT_OPTIONS = [
    ('jpeg', 'JPEG'),
    ('png', 'PNG'),
]

# 字段规格：(字段名, 中文标签, 说明[, 控件类型[, 枚举选项]])
# 控件类型缺省时按 configuration_utils 的 converter 推断：
# bool/int/list/path/pattern/textarea，其余 text。
FIELD_GROUPS: List[Tuple[str, str, str, List[tuple]]] = [
    ('translate', '翻译', '简介/标题译成中文，失败自动回退原文，不阻塞整理。', [
        ('translate_engine', '调用方式', 'OpenAI 兼容 API 可配 Base URL/Key/模型；谷歌免费免 Key。', 'select', TRANSLATE_ENGINE_OPTIONS),
        ('translate_base_url', 'Base URL', 'OpenAI 兼容接口地址，例如 http://192.168.1.250:8788/v1。'),
        ('translate_api_key', 'API Key', '留空表示不修改已保存的 Key。', 'password'),
        ('translate_model', '模型', '可从列表选择，也可手动输入模型名。', 'model'),
        ('translate_mode', '翻译模式', '默认只翻译简介，标题保留原文。', 'select', TRANSLATE_MODE_OPTIONS),
        ('translate_prompt', '翻译提示词', 'OpenAI 引擎的 system 提示词。', 'textarea'),
        ('translate_timeout', '超时（秒）', '单次翻译请求超时。'),
        ('translate_retries', '失败重试次数', '失败后额外重试的次数，仍失败则回退原文。'),
        ('translate_cache', '启用翻译缓存', '相同文本只译一次，避免重复扣费。'),
    ]),
    ('organize', '整理与字幕', '字幕跟随、重复处置与 watchdog 目录。', [
        ('subtitle_follow', '字幕跟随', '同名字幕随视频一起整理改名。'),
        ('subtitle_extensions', '字幕扩展名', '逗号分隔，例如 srt, ass, vtt。'),
        ('duplicate_policy', '重复文件处置', 'dest 目录已有同名文件时如何处理。', 'select', DUPLICATE_POLICY_OPTIONS),
        ('watch_dir', '监控目录 watch_dir', '新下载文件放这里，自动处理。'),
        ('work_dir', '工作目录 work_dir', '处理中的临时目录，应保持为空。'),
        ('failed_dir', '失败目录 failed_dir', '未匹配文件移到这里，可在「文件」页手动处理。'),
        ('dest_dir', '整理完成目录 dest_dir', '整理好的文件输出到这里。'),
        ('new_relative_path_name', '输出路径模板', '相对 dest_dir 的路径，默认 {title_year}/{title_year}.{ext}，即「标题 (年份)」文件夹/文件同名；{tpdb_name} 为 TPDB 原样「站点 - 日期 - 标题」。'),
        ('new_relative_path_name_scene', '输出路径模板（场景）', '留空则用上面的通用模板。'),
        ('new_relative_path_name_movie', '输出路径模板（电影）', '留空则用上面的通用模板。'),
        ('new_relative_path_name_jav', '输出路径模板（JAV）', '留空则用上面的通用模板。'),
        ('del_other_files', '删除目录内其他文件', '处理目录时删除除最大视频外的其他文件，慎开。'),
        ('ignored_dir_regex', '忽略目录正则', '监控目录中匹配此正则的路径会被忽略。'),
        ('retry_time', '失败重试时间', '每天重试失败文件的时间，格式 HH:MM。'),
        ('extra_sleep_time', '额外等待（秒）', '发现新文件后多等一会儿，确保拷贝完成。'),
        ('queue_limit', '队列上限', '0 表示不限。'),
        ('queue_sleep_time', '队列检查间隔（秒）', '队列满时多久检查一次。'),
        ('min_file_size', '最小文件大小（MB）', '小于此大小的视频不处理（疑似样本）。'),
    ]),
    ('metadata', '元数据与图片', 'nfo、图片下载与 mp4 内嵌标签。', [
        ('write_nfo', '写 nfo 文件', 'Emby/Jellyfin 可读的 nfo，字段对齐 mdcng。'),
        ('enabled_poster', '下载海报等图片', '下载 poster/fanart/thumb 图片。'),
        ('download_type', '下载图片类型', '逗号分隔，可选 poster, background, performer。'),
        ('image_format', '图片格式', '下载图片保存为 JPEG 或 PNG。', 'select', IMAGE_FORMAT_OPTIONS),
        ('download_performer_images', '下载演员头像', '默认关。'),
        ('download_trailer', '下载预告片', '默认关。'),
        ('trailer_location', '预告片位置', '相对成品文件的路径，例如 trailer/trailer.{ext}，留空不下载。'),
        ('enabled_tagging', 'mp4 内嵌标签', '把元数据写进 mp4 文件内部，默认关。'),
        ('enable_metadataapi_genres', '使用 TPDB 标签', '把 ThePornDB 的 genres 写进 nfo/标签。'),
        ('default_genre', '默认标签', '不使用 TPDB 标签时写入的单个 genre。'),
        ('language', '音轨语言', 'ISO 639-3 代码，例如 eng，留空不处理。'),
        ('mark_collected', '在 TPDB 标记已收藏', '匹配成功后在 ThePornDB 标记 collected。'),
        ('use_disambiguation', '演员名消歧', '演员重名时带消歧后缀。'),
    ]),
    ('naming', '基本与命名', 'ThePornDB 令牌与文件名解析/命名模板。', [
        ('porndb_token', 'ThePornDB API Token', '注册地址 theporndb.net，留空表示不修改。', 'password'),
        ('name_parser', '文件名解析模板', '不懂正则不要改。'),
        ('inplace_name', '原地命名模板', '可用变量：{title_year}（标题 (年份)）、{tpdb_name}（站点 - 日期 - 标题）、{display_date}、{number}、{site}、{full_site}、{date}、{name}、{title}、{performers}、{ext} 等。'),
        ('inplace_name_scene', '原地命名模板（场景）', '留空则用通用模板。'),
        ('inplace_name_movie', '原地命名模板（电影）', '留空则用通用模板。'),
        ('inplace_name_jav', '原地命名模板（JAV）', '留空则用通用模板。'),
        ('prefer_dir_name_if_available', '优先用目录名匹配', '目录名比文件名更规范时开启。'),
        ('target_extensions', '目标扩展名', '逗号分隔，例如 mp4, mkv, avi。'),
        ('convert_container_to', '转换容器格式', '例如 mp4、mkv，不转码只换容器，留空不转换。'),
        ('path_cleanup', '清理最终文件名', '去掉文件名中的特殊字符。'),
        ('plex_hack', 'Plex 兼容处理', '去掉电影名中的 S##E## 以便 Plex 显示。'),
        ('max_performer_names', '演员名匹配上限', '用演员名猜匹配时的最大人数，越大越慢。'),
        ('sites_with_no_date_info', '无日期信息的站点', '逗号分隔，这些站点匹配时不校验日期。'),
        ('movie_data_preferred', '优先按电影匹配的站点', '逗号分隔。'),
        ('vr_studios', 'VR 站点', '逗号分隔。'),
        ('vr_tags', 'VR 标签', '逗号分隔。'),
        ('site_abbreviations', '站点缩写映射', 'JSON 对象，例如 {"bex": "BrazzersExxtra"}。', 'textarea'),
    ]),
    ('phash', '匹配与感知哈希', 'PHash 匹配相关开关。', [
        ('search_phash', '用 PHash 匹配', '计算感知哈希辅助匹配。'),
        ('send_phash', '回传 PHash', '按名称匹配成功时把 PHash 发给 TPDB。'),
        ('use_alt_phash_tool', '使用备用 PHash 工具', '生成更快但兼容性略差。'),
        ('max_ffmpeg_workers', 'ffmpeg 并发数', '备用 PHash 工具的并发，留空自动。'),
        ('use_gpu', 'PHash 使用 GPU', '备用 PHash 工具是否用 GPU。'),
    ]),
    ('duplicates', '重复视频', '同一视频多个版本时保留哪个。', [
        ('preserve_duplicates', '保留重复视频', '关掉后按分辨率/编码只留最好的一个。'),
        ('max_desired_resolutions', '最高期望分辨率', '例如 1080、2160，-1 表示不限。'),
        ('desired_codec', '期望编码顺序', '逗号分隔，靠前优先，例如 hevc, h264。'),
    ]),
    ('database', '数据库与缓存', '本地数据库与 HTTP 请求缓存。', [
        ('use_database', '使用本地数据库', '记录已处理文件等信息。'),
        ('database_path', '数据库路径', '数据库与缓存文件所在位置。'),
        ('use_requests_cache', '缓存 HTTP 请求', '缓存对 TPDB 的请求。'),
        ('requests_cache_expire_minutes', '请求缓存过期（分钟）', ''),
        ('override_tpdb_address', 'TPDB 接口地址覆盖', '一般留空，仅测试时填。'),
    ]),
    ('permissions', '权限与日志', '文件权限与处理日志。', [
        ('update_permissions_ownership', '更新文件权限/属主', '关掉后下面四项不生效。'),
        ('set_uid', '文件属主 UID', '留空不改。'),
        ('set_gid', '文件属组 GID', '留空不改。'),
        ('set_dir_permissions', '目录权限', '例如 775。'),
        ('set_file_permissions', '文件权限', '例如 664。'),
        ('write_namer_log', '写成功日志', '在成品旁写匹配对比日志。'),
        ('write_namer_failed_log', '写失败日志', '在失败文件旁写日志，「文件」页可查看。'),
    ]),
    ('web', 'Web 与通知', 'Web 界面与 Webhook。', [
        ('web', '启用 Web 界面', 'watchdog 运行时同时开 Web 服务，改后需重启生效。'),
        ('port', 'Web 端口', '改后需重启生效。'),
        ('host', 'Web 监听地址', '0.0.0.0 表示所有网卡，改后需重启生效。'),
        ('web_root', 'Web 根路径', '反向代理子路径时填，例如 /namer，留空为根。'),
        ('allow_delete_files', '允许在 Web 删除文件', '「文件」页出现删除按钮。'),
        ('add_columns_from_log', '失败列表显示日志列', '显示匹配度/PHash/OSHash 列。'),
        ('add_complete_column', '失败列表显示完成时间列', ''),
        ('webhook_enabled', '启用 Webhook 通知', '整理成功后发 HTTP POST 通知。'),
        ('webhook_url', 'Webhook 地址', ''),
    ]),
    ('advanced', '高级', '调试与特殊模式，不懂不要改。', [
        ('debug', '调试日志', '日志级别调到 debug。'),
        ('console_format', '日志格式', 'loguru 格式串。'),
        ('manual_mode', '手动模式', '匹配成功也进失败目录，手动确认。'),
        ('diagnose_errors', '错误诊断详情', '日志可能带出 Token，分享日志前先检查。'),
    ]),
]

# 空字符串应转成 None 的可选字段
_EMPTY_AS_NONE = {
    'inplace_name_scene', 'inplace_name_movie', 'inplace_name_jav',
    'new_relative_path_name_scene', 'new_relative_path_name_movie', 'new_relative_path_name_jav',
    'convert_container_to', 'language',
}
# 不允许为空的文本字段
_REQUIRED_TEXT = {'name_parser', 'inplace_name', 'new_relative_path_name', 'host', 'ignored_dir_regex'}
# 不允许为空的路径字段
_REQUIRED_PATH = {'watch_dir', 'work_dir', 'failed_dir', 'dest_dir', 'database_path'}
# 整数范围：字段 -> (最小, 最大)，None 表示不限
_INT_RANGES = {
    'port': (1, 65535),
    'translate_timeout': (1, 600),
    'translate_retries': (0, 10),
    'min_file_size': (0, None),
    'max_performer_names': (0, None),
    'requests_cache_expire_minutes': (0, None),
    'extra_sleep_time': (0, None),
    'queue_limit': (0, None),
    'queue_sleep_time': (0, None),
}
_URL_FIELDS = {'translate_base_url', 'webhook_url', 'override_tpdb_address'}
_DOWNLOAD_TYPES = {'poster', 'background', 'performer'}


def _specs() -> Dict[str, tuple]:
    specs: Dict[str, tuple] = {}
    for _group_id, _title, _desc, fields in FIELD_GROUPS:
        for spec in fields:
            specs[spec[0]] = spec
    return specs


def _field_type(name: str, spec: tuple, converter_name: Optional[str]) -> str:
    if len(spec) > 3 and spec[3]:
        return spec[3]
    return {
        'to_bool': 'bool',
        'to_int': 'int',
        'to_str_list_lower': 'list',
        'to_path': 'path',
        'to_pattern': 'text',
        'to_site_abbreviation': 'textarea',
    }.get(converter_name or '', 'text')


def build_settings(config: Any) -> List[Dict[str, Any]]:
    """给设置页模板的分组数据。敏感字段 value 恒为空，只给 is_set。"""
    from namer.configuration_utils import field_info

    groups: List[Dict[str, Any]] = []
    for group_id, title, description, fields in FIELD_GROUPS:
        group_fields = []
        for spec in fields:
            name, label, help_text = spec[0], spec[1], spec[2]
            info = field_info.get(name)
            converter_name = info[1].__name__ if info and info[1] else None
            from_converter = info[2] if info else None
            field_type = _field_type(name, spec, converter_name)
            raw_value = getattr(config, name, None)

            field: Dict[str, Any] = {
                'name': name,
                'label': label,
                'help': help_text,
                'type': field_type,
                'sensitive': name in SENSITIVE_FIELDS,
                'options': [{'value': value, 'label': text} for value, text in spec[4]] if len(spec) > 4 and spec[4] else [],
            }
            if name in SENSITIVE_FIELDS:
                field['value'] = ''
                field['is_set'] = bool(raw_value)
                field['placeholder'] = '已设置，留空表示不修改' if raw_value else '未设置，请输入'
            elif field_type == 'bool':
                field['value'] = bool(raw_value)
            elif raw_value is None:
                field['value'] = ''
            elif from_converter is not None:
                field['value'] = from_converter(raw_value)
            else:
                field['value'] = str(raw_value)
            group_fields.append(field)
        groups.append({'id': group_id, 'title': title, 'description': description, 'fields': group_fields})
    return groups


def resolve_config_file(config: Any) -> Path:
    """配置文件路径：config.config_file > 环境变量 NAMER_CONFIG > /config/namer.cfg。"""
    config_file = getattr(config, 'config_file', None)
    if config_file:
        return Path(config_file).expanduser()
    env_path = os.environ.get('NAMER_CONFIG')
    if env_path:
        return Path(env_path).expanduser()
    return Path('/config/namer.cfg')


def write_config(config: Any) -> Path:
    """把 config 写回配置文件（to_ini，权限 600，原子替换）。"""
    from configupdater import ConfigUpdater

    from namer.configuration_utils import to_ini

    target = resolve_config_file(config)
    target.parent.mkdir(parents=True, exist_ok=True)

    if target.is_file():
        # 从现有文件加载，保留原有注释与未知项，再覆盖已知字段
        updater = ConfigUpdater(allow_no_value=True)
        updater.read(target, encoding='UTF-8')
        config.config_updater = updater
    elif getattr(config, 'config_updater', None) is None:
        config.config_updater = ConfigUpdater(allow_no_value=True)

    text = to_ini(config)
    tmp = target.with_name(target.name + '.tmp')
    try:
        tmp.write_text(text, encoding='UTF-8')
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
        os.chmod(target, 0o600)
    finally:
        if tmp.exists():
            tmp.unlink()
    config.config_file = target
    return target


def _convert_value(name: str, raw: Any, spec: tuple, info: tuple) -> Any:
    """把前端传来的值转成 config 字段类型，失败抛 ValueError（中文消息）。"""
    from namer.configuration_utils import to_bool, to_int, to_path, to_pattern, to_site_abbreviation, to_str_list_lower

    converter_name = info[1].__name__ if info and info[1] else None
    field_type = _field_type(name, spec, converter_name)

    if field_type == 'bool':
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)):
            return bool(raw)
        text = str(raw).strip().lower()
        if text in ('true', '1', 'yes', 'on'):
            return bool(to_bool('True'))
        if text in ('false', '0', 'no', 'off', ''):
            return bool(to_bool('False'))
        raise ValueError('开关值不正确')

    if field_type == 'int':
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return None
        try:
            value = to_int(str(raw).strip())
        except (TypeError, ValueError):
            raise ValueError('必须是整数') from None
        low, high = _INT_RANGES.get(name, (None, None))
        if low is not None and value is not None and value < low:
            raise ValueError(f'不能小于 {low}')
        if high is not None and value is not None and value > high:
            raise ValueError(f'不能大于 {high}')
        return value

    if field_type == 'list':
        if isinstance(raw, (list, tuple)):
            text = ', '.join(str(item) for item in raw)
        else:
            text = str(raw or '')
        values = [item.lstrip('.') if name in ('subtitle_extensions', 'target_extensions') else item
                  for item in to_str_list_lower(text)]
        values = [item for item in values if item]
        if name == 'download_type':
            invalid = [item for item in values if item not in _DOWNLOAD_TYPES]
            if invalid:
                raise ValueError(f'不支持的图片类型：{", ".join(invalid)}（可选 poster, background, performer）')
        return values

    if field_type == 'path':
        text = str(raw or '').strip()
        if not text:
            if name in _REQUIRED_PATH:
                raise ValueError('不能为空')
            return None
        return to_path(text)

    if name == 'ignored_dir_regex':
        text = str(raw or '').strip()
        if not text:
            raise ValueError('不能为空')
        try:
            return to_pattern(text)
        except re.error as error:
            raise ValueError(f'正则不正确：{error}') from None

    if name == 'site_abbreviations':
        text = str(raw or '').strip()
        if text:
            try:
                parsed = json.loads(text)
            except ValueError:
                raise ValueError('必须是 JSON 对象，例如 {"bex": "BrazzersExxtra"}') from None
            if not isinstance(parsed, dict):
                raise ValueError('必须是 JSON 对象，例如 {"bex": "BrazzersExxtra"}')
        return to_site_abbreviation(text or None)

    # select / password / model / textarea / text
    text = '' if raw is None else str(raw).strip()
    if field_type == 'select':
        options = [value for value, _label in (spec[4] if len(spec) > 4 and spec[4] else [])]
        if options and text not in options:
            raise ValueError(f'只能选：{", ".join(options)}')
        return text
    if name in _REQUIRED_TEXT and not text:
        raise ValueError('不能为空')
    if name in _URL_FIELDS and text:
        if not text.startswith(('http://', 'https://')):
            raise ValueError('必须以 http:// 或 https:// 开头')
        text = text.rstrip('/')
    if name == 'retry_time' and text and not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', text):
        raise ValueError('格式应为 HH:MM，例如 03:30')
    if not text and name in _EMPTY_AS_NONE:
        return None
    return text


def apply_settings(config: Any, data: Any) -> Dict[str, Any]:
    """
    校验并保存设置。返回 {ok, message, updated, ignored, errors}。
    未知字段忽略并列在 ignored；敏感字段留空/掩码表示不修改；
    任一字段校验失败则整单不保存；写文件失败回滚内存中的修改。
    """
    from namer.configuration_utils import field_info

    if not isinstance(data, dict):
        return {'ok': False, 'message': '保存失败：请求数据格式不正确', 'updated': [], 'ignored': [], 'errors': {}}

    specs = _specs()
    pending: Dict[str, Any] = {}
    ignored: List[str] = []
    errors: Dict[str, str] = {}

    for name, raw in data.items():
        if name not in field_info or name not in specs:
            ignored.append(str(name))
            continue
        if name in SENSITIVE_FIELDS:
            text = '' if raw is None else str(raw).strip()
            if not text or set(text) == {'*'}:
                continue  # 留空/掩码 = 不修改
        try:
            pending[name] = _convert_value(name, raw, specs[name], field_info[name])
        except ValueError as error:
            errors[name] = f'{specs[name][1]}：{error}'

    if errors:
        return {
            'ok': False,
            'message': '保存失败：' + '；'.join(errors.values()),
            'updated': [],
            'ignored': ignored,
            'errors': errors,
        }

    missing = object()
    snapshot = {name: getattr(config, name, missing) for name in pending}
    old_updater = getattr(config, 'config_updater', missing)
    old_config_file = getattr(config, 'config_file', missing)
    for name, value in pending.items():
        setattr(config, name, value)

    try:
        target = write_config(config)
    except Exception as error:  # noqa: BLE001 - 写失败回滚并报中文错误
        for name, value in snapshot.items():
            if value is missing:
                if hasattr(config, name):
                    delattr(config, name)
            else:
                setattr(config, name, value)
        if old_updater is missing:
            if hasattr(config, 'config_updater'):
                delattr(config, 'config_updater')
        else:
            config.config_updater = old_updater
        if old_config_file is missing:
            if hasattr(config, 'config_file'):
                delattr(config, 'config_file')
        else:
            config.config_file = old_config_file
        return {
            'ok': False,
            'message': f'保存失败：写入配置文件出错（{error}），设置未生效',
            'updated': [],
            'ignored': ignored,
            'errors': {},
        }

    return {
        'ok': True,
        'message': f'设置已保存到 {target}，立即生效（Web 端口/监听等需重启）',
        'updated': sorted(pending.keys()),
        'ignored': ignored,
        'errors': {},
    }
