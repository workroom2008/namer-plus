"""
中文翻译：OpenAI 兼容 API / 谷歌免费翻译。

设计原则：
- 任何失败（网络、超时、空结果、配置不全）都返回原文，绝不阻塞整理流程。
- API Key 只进请求头，绝不写日志、绝不出现在异常/返回消息里。
- config 用鸭子类型读取（NamerConfig / SimpleNamespace / dict 均可），
  本模块不 import configuration，避免循环依赖。
"""

import hashlib
import re
import json
import os
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

logger = logging.getLogger(__name__)

GOOGLE_TRANSLATE_URL = 'https://translate.googleapis.com/translate_a/single'
DEFAULT_BASE_URL = 'http://192.168.1.250:8788/v1'
DEFAULT_MODEL = 'glm-5.4'
DEFAULT_PROMPT = '你是中文剧情简介编辑。把用户给的英文简介改写成自然口语化的简体中文剧情介绍，像人写的、不像机器翻译：按中文习惯重组句式，长句拆短，少用被动句和长定语，不逐词直译；人名、站点名保留英文原文，不要音译；长度和原文相当，不扩写、不删减、不加评价。只输出译文，不要解释、引号、标题。示例——英文：She has everything she ever wanted, until the day her past comes knocking at the door. 中文：她想要的都有了，直到有一天，过去找上了门。照这个口吻译。'

OLD_DEFAULT_PROMPTS = {
    '把下面的英文剧情简介译成简体中文，写得像中文影评里的剧情介绍，读起来是人话、不像机器翻译。按中文表达习惯重组句式，不要逐词直译；少用被动句、长定语和欧化句式，长句拆短，语气自然顺口。人名、站点名等专有名词保留原文。只输出译文，不要解释，不要加引号，不要加标题。',
    '将下面的英文翻译成自然流畅的简体中文，只输出译文，不要解释，不要加引号。保留人名、站点名等专有名词原文。',
}


def effective_prompt(prompt) -> str:
    """存量旧默认提示词自动升级为新版；用户自定义不覆盖。"""
    value = str(prompt or '').strip()
    return DEFAULT_PROMPT if not value or value in OLD_DEFAULT_PROMPTS else value


# 内存缓存：key -> 译文。文件缓存见 _cache_file()。
_memory_cache: Dict[str, str] = {}
_cache_lock = threading.Lock()
_file_cache_loaded: Dict[str, Dict[str, str]] = {}


def _cfg(config: Any, name: str, default: Any = None) -> Any:
    if config is None:
        return default
    if isinstance(config, dict):
        value = config.get(name, default)
    else:
        value = getattr(config, name, default)
    return default if value is None else value


def _sanitize(message: str, api_key: Optional[str]) -> str:
    """把消息里可能出现的 key 抹掉。"""
    text = str(message)
    if api_key:
        text = text.replace(str(api_key), '***')
    return text


def _normalize_base_url(base_url: Optional[str]) -> str:
    base = (base_url or DEFAULT_BASE_URL).strip().rstrip('/')
    return base or DEFAULT_BASE_URL


# ---------------------------------------------------------------------------
# 缓存
# ---------------------------------------------------------------------------

def _cache_key(engine: str, model: str, prompt: str, text: str) -> str:
    raw = '\x00'.join([engine or '', model or '', prompt or '', text])
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _cache_file(config: Any) -> Optional[Path]:
    """文件缓存放在 database_path 的同级目录下：<同目录>/translate_cache.json。"""
    database_path = _cfg(config, 'database_path')
    if not database_path:
        return None
    try:
        return Path(database_path).expanduser().parent / 'translate_cache.json'
    except Exception:  # noqa: BLE001 - 缓存路径异常不能影响翻译
        return None


def _load_file_cache(path: Path) -> Dict[str, str]:
    key = str(path)
    with _cache_lock:
        if key in _file_cache_loaded:
            return _file_cache_loaded[key]
        data: Dict[str, str] = {}
        try:
            if path.is_file():
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    data = {str(k): str(v) for k, v in loaded.items() if v}
        except Exception:  # noqa: BLE001 - 缓存损坏就当没有
            data = {}
        _file_cache_loaded[key] = data
        return data


def _save_file_cache(path: Path, data: Dict[str, str]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        tmp.replace(path)
    except Exception:  # noqa: BLE001 - 写缓存失败不影响翻译结果
        logger.debug('翻译缓存写入失败：%s', path)


def _cache_get(config: Any, key: str) -> Optional[str]:
    with _cache_lock:
        if key in _memory_cache:
            return _memory_cache[key]
    path = _cache_file(config)
    if path is not None:
        value = _load_file_cache(path).get(key)
        if value:
            with _cache_lock:
                _memory_cache[key] = value
            return value
    return None


def _cache_put(config: Any, key: str, value: str) -> None:
    with _cache_lock:
        _memory_cache[key] = value
    path = _cache_file(config)
    if path is not None:
        data = _load_file_cache(path)
        with _cache_lock:
            data[key] = value
            snapshot = dict(data)
        _save_file_cache(path, snapshot)


def clear_cache() -> None:
    """清空内存缓存（测试用）。"""
    with _cache_lock:
        _memory_cache.clear()
        _file_cache_loaded.clear()


# ---------------------------------------------------------------------------
# 引擎调用（失败抛异常，由上层决定回退原文还是报中文错误）
# ---------------------------------------------------------------------------

def _openai_chat(text: str, base_url: str, api_key: str, model: str, prompt: str, timeout: float) -> str:
    url = f'{_normalize_base_url(base_url)}/chat/completions'
    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'
    payload = {
        'model': model or DEFAULT_MODEL,
        'messages': [
            {'role': 'system', 'content': prompt or DEFAULT_PROMPT},
            {'role': 'user', 'content': text},
        ],
        'temperature': 0.6,
        'chat_template_kwargs': {'enable_thinking': False},
    }
    response = requests.post(url, json=payload, headers=headers, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    choices = data.get('choices') or []
    if not choices:
        raise ValueError('接口未返回 choices')
    message = choices[0].get('message') or {}
    content = message.get('content')
    if content is None:
        content = choices[0].get('text')
    if isinstance(content, list):  # 部分兼容接口返回分段 content
        content = ''.join(str(part.get('text', '')) if isinstance(part, dict) else str(part) for part in content)
    result = re.sub(r'<think>.*?</think>', '', str(content or ''), flags=re.S).strip()
    if not result:
        raise ValueError('接口返回了空译文')
    return result


def _google_translate(text: str, timeout: float) -> str:
    params = {'client': 'gtx', 'sl': 'auto', 'tl': 'zh-CN', 'dt': 't', 'q': text}
    headers = {'User-Agent': 'Mozilla/5.0 (compatible; NamerPlus/1.0)'}
    response = requests.get(GOOGLE_TRANSLATE_URL, params=params, headers=headers, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    # 形如 [[["译文","原文",null,null,3], ...], null, "en", ...]
    segments = data[0] if isinstance(data, list) and data else None
    if not segments:
        raise ValueError('谷歌翻译未返回译文')
    result = ''.join(str(seg[0]) for seg in segments if isinstance(seg, (list, tuple)) and seg and seg[0]).strip()
    if not result:
        raise ValueError('谷歌翻译返回了空译文')
    return result


def _translate_via_engine(text: str, config: Any, engine: Optional[str] = None,
                          base_url: Optional[str] = None, api_key: Optional[str] = None,
                          model: Optional[str] = None, timeout: Optional[float] = None) -> str:
    """按引擎真实调用一次（不含重试/缓存/模式判断），失败抛异常。"""
    engine = (engine or _cfg(config, 'translate_engine', 'openai') or 'openai').strip().lower()
    timeout_value = timeout if timeout is not None else _cfg(config, 'translate_timeout', 60)
    try:
        timeout_value = float(timeout_value)
    except (TypeError, ValueError):
        timeout_value = 60.0
    if timeout_value <= 0:
        timeout_value = 60.0

    if engine == 'google':
        return _google_translate(text, timeout_value)

    return _openai_chat(
        text,
        base_url if base_url is not None else _cfg(config, 'translate_base_url', DEFAULT_BASE_URL),
        api_key if api_key is not None else (_cfg(config, 'translate_api_key', '') or ''),
        model if model is not None else _cfg(config, 'translate_model', DEFAULT_MODEL),
        effective_prompt(_cfg(config, 'translate_prompt', DEFAULT_PROMPT)),
        timeout_value,
    )


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------

def _split_chunks(text: str, limit: int = 700) -> List[str]:
    if len(text) <= limit:
        return [text]
    sentences = re.split(r'(?<=[.!?。！？])\s+', text)
    chunks, current = [], ''
    for sentence in sentences:
        if current and len(current) + len(sentence) + 1 > limit:
            chunks.append(current)
            current = sentence
        else:
            current = f'{current} {sentence}'.strip()
    if current:
        chunks.append(current)
    return chunks or [text]


def translate_text(text: Optional[str], config: Any = None) -> str:
    """
    把 text 译成简体中文。模式为 none、文本为空或任何失败时返回原文。
    translate_retries 为失败后的额外重试次数。
    """
    if not text or not str(text).strip():
        return text or ''

    original = str(text)
    mode = str(_cfg(config, 'translate_mode', 'plot') or 'plot').strip().lower()
    if mode == 'none':
        return original

    engine = str(_cfg(config, 'translate_engine', 'openai') or 'openai').strip().lower()
    model = str(_cfg(config, 'translate_model', DEFAULT_MODEL) or '')
    prompt = effective_prompt(_cfg(config, 'translate_prompt', DEFAULT_PROMPT))
    use_cache = bool(_cfg(config, 'translate_cache', True))
    cache_key = _cache_key(engine, model if engine != 'google' else '', prompt if engine != 'google' else '', original)

    if use_cache:
        cached = _cache_get(config, cache_key)
        if cached:
            return cached

    try:
        retries = int(_cfg(config, 'translate_retries', 2))
    except (TypeError, ValueError):
        retries = 2
    retries = max(0, retries)
    # 小模型单次已等很久时少重试，避免超时叠加：超时>=120秒最多重试1次。
    try:
        timeout_cfg = float(_cfg(config, 'translate_timeout', 60) or 60)
    except (TypeError, ValueError):
        timeout_cfg = 60.0
    if timeout_cfg >= 120:
        retries = min(retries, 1)

    # 长简介按句分段翻译再拼接，避免小模型一次吃太长导致漏译/机械。
    chunks = _split_chunks(original)
    if len(chunks) > 1:
        parts = [translate_text(chunk, config) for chunk in chunks]
        if all(part and part != chunk for part, chunk in zip(parts, chunks)):
            joined = ''.join(parts)
            if use_cache:
                _cache_put(config, cache_key, joined)
            return joined
        return original

    last_error: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            result = _translate_via_engine(original, config)
            if result and result.strip():
                result = result.strip()
                if use_cache:
                    _cache_put(config, cache_key, result)
                return result
            last_error = ValueError('译文为空')
        except Exception as error:  # noqa: BLE001 - 翻译失败一律回退原文
            last_error = error
        if attempt < retries:
            # 502/429/超时类退避重试：2s、5s、10s…
            time.sleep(min(2.0 * (2.5 ** attempt), 15.0))

    api_key = _cfg(config, 'translate_api_key', '') or ''
    logger.warning('翻译失败，已回退原文：%s', _sanitize(str(last_error), api_key))
    try:
        from namer.status import STATUS
        STATUS.note_translate_failure(_sanitize(str(last_error), api_key))
    except Exception:  # noqa: BLE001
        pass
    return original


def translate_metadata(info: Any, config: Any = None) -> Any:
    """
    按 translate_mode 翻译 info.name / info.description（原地修改并返回 info）。
    原文保存在 info.original_name / info.original_description；
    若字段已存在且非空则不覆盖（兼容另一路预先加好的字段）。
    """
    if info is None:
        return info
    mode = str(_cfg(config, 'translate_mode', 'plot') or 'plot').strip().lower()
    if mode == 'none':
        return info

    if mode in ('title', 'title_plot'):
        name = getattr(info, 'name', None)
        if name and str(name).strip():
            if not getattr(info, 'original_name', None):
                try:
                    info.original_name = name
                except Exception:  # noqa: BLE001 - 只读对象就跳过保存原文
                    pass
            translated = translate_text(str(name), config)
            if translated and translated != name:
                try:
                    info.name = translated
                except Exception:  # noqa: BLE001
                    pass

    if mode in ('plot', 'title_plot'):
        description = getattr(info, 'description', None)
        if description and str(description).strip():
            if not getattr(info, 'original_description', None):
                try:
                    info.original_description = description
                except Exception:  # noqa: BLE001
                    pass
            translated = translate_text(str(description), config)
            if translated and translated != description:
                try:
                    info.description = translated
                except Exception:  # noqa: BLE001
                    pass

    return info


# 兼容别名
translate_info = translate_metadata


def list_models(base_url: Any = None, api_key: Optional[str] = None, timeout: Optional[float] = None,
                config: Any = None) -> List[str]:
    """
    GET {base_url}/models，返回模型 id 列表（去重、保持接口顺序）。
    base_url 也可以直接传 config 对象。失败抛 RuntimeError（中文消息，不含 key）。
    """
    if base_url is not None and not isinstance(base_url, str):
        config = base_url
        base_url = None
    base = _normalize_base_url(base_url if base_url else _cfg(config, 'translate_base_url', DEFAULT_BASE_URL))
    key = api_key if api_key else (_cfg(config, 'translate_api_key', '') or '')
    timeout_value = timeout if timeout is not None else _cfg(config, 'translate_timeout', 30)
    try:
        timeout_value = float(timeout_value)
    except (TypeError, ValueError):
        timeout_value = 30.0
    if timeout_value <= 0:
        timeout_value = 30.0

    headers = {}
    if key:
        headers['Authorization'] = f'Bearer {key}'
    try:
        response = requests.get(f'{base}/models', headers=headers, timeout=timeout_value)
        response.raise_for_status()
        data = response.json()
    except Exception as error:  # noqa: BLE001
        raise RuntimeError(f'获取模型列表失败：{_sanitize(str(error), key)}') from None

    items = data.get('data') if isinstance(data, dict) else data
    models: List[str] = []
    for item in items or []:
        model_id = item.get('id') if isinstance(item, dict) else item
        if model_id and str(model_id) not in models:
            models.append(str(model_id))
    return models


def test_connection(config: Any = None, base_url: Optional[str] = None, api_key: Optional[str] = None,
                    model: Optional[str] = None, engine: Optional[str] = None,
                    timeout: Optional[float] = None) -> Tuple[bool, str]:
    """
    真实调用一次验证翻译配置，返回 (是否成功, 中文消息)，消息不含 key。
    OpenAI 引擎且给了模型时用小文本调 chat，否则调 /models；谷歌引擎直接译一小句。
    第一个参数也可以直接传 base_url 字符串。
    """
    if isinstance(config, str) and base_url is None:
        base_url = config
        config = None

    engine_value = (engine or _cfg(config, 'translate_engine', 'openai') or 'openai').strip().lower()
    key = api_key if api_key else (_cfg(config, 'translate_api_key', '') or '')
    model_value = model if model is not None else _cfg(config, 'translate_model', DEFAULT_MODEL)
    base = base_url if base_url else _cfg(config, 'translate_base_url', DEFAULT_BASE_URL)

    try:
        if engine_value == 'google':
            result = _translate_via_engine('Hello, this is a test.', config, engine='google', timeout=timeout)
            return True, f'连接成功（谷歌免费翻译），测试译文：{result[:60]}'

        if model_value:
            result = _translate_via_engine(
                'Hello, this is a test.', config, engine='openai',
                base_url=base, api_key=key, model=model_value, timeout=timeout,
            )
            return True, f'连接成功，模型 {model_value} 可用，测试译文：{result[:60]}'

        models = list_models(base, key, timeout, config=config)
        return True, f'连接成功，共获取到 {len(models)} 个模型'
    except Exception as error:  # noqa: BLE001
        return False, f'连接失败：{_sanitize(str(error), key)}'
