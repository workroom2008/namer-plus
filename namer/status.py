"""处理进度状态：供 Web 首页进度区与 /api/status 轮询。

单进程内线程安全单例。处理流程各阶段调用 set_stage 打点，
完成/失败调用 finish 记录最近列表与计数，空闲时明确 idle。
"""

import threading
import time
from collections import deque
from pathlib import Path
from typing import Optional

STAGE_LABELS = {
    'idle': '空闲，监控 watch 中',
    'scanning': '扫描待处理文件',
    'queued': '已入队，等待处理',
    'hashing': '计算视频哈希',
    'searching': '查询 ThePornDB',
    'probing': '读取视频信息',
    'translating': '翻译简介',
    'downloading_images': '下载图片',
    'writing_nfo': '写入 nfo',
    'moving': '移动到最终位置',
    'tagging': '写入文件标签',
    'processing': '处理中',
    'done': '处理完成',
    'failed': '处理失败',
}

# 阶段顺序用于前端进度百分比（近似）
STAGE_ORDER = ['scanning', 'hashing', 'searching', 'probing', 'moving', 'translating', 'downloading_images', 'writing_nfo', 'tagging', 'done']


class ProcessingStatus:
    def __init__(self):
        self._lock = threading.Lock()
        self._reset_locked()

    def _reset_locked(self):
        self._busy = False
        self._stage = 'idle'
        self._current_file: Optional[str] = None
        self._started_at: Optional[float] = None
        self._last_activity_at = time.time()
        self._completed = 0
        self._failed = 0
        self._recent = deque(maxlen=5)
        self._last_error: Optional[str] = None
        self._translate_failed = 0
        self._last_translate_error: Optional[str] = None

    def reset(self):
        with self._lock:
            self._reset_locked()

    def set_stage(self, stage: str, current_file=None):
        with self._lock:
            self._busy = stage not in ('idle', 'done', 'failed')
            self._stage = stage
            if current_file is not None:
                name = Path(str(current_file)).name
                if name != self._current_file:
                    self._started_at = time.time()
                self._current_file = name
            if self._busy and self._started_at is None:
                self._started_at = time.time()
            self._last_activity_at = time.time()

    def finish(self, success: bool, current_file=None, message: str = ''):
        with self._lock:
            name = Path(str(current_file)).name if current_file else (self._current_file or '')
            if success:
                self._completed += 1
            else:
                self._failed += 1
                self._last_error = message or name
            self._recent.appendleft({
                'file': name,
                'success': bool(success),
                'message': message,
                'finished_at': time.time(),
            })
            self._busy = False
            self._stage = 'idle'
            self._current_file = None
            self._started_at = None
            self._last_activity_at = time.time()

    def clear_history(self):
        """清最近列表与计数，不动当前任务。"""
        with self._lock:
            self._recent.clear()
            self._completed = 0
            self._failed = 0
            self._last_error = None
            self._translate_failed = 0
            self._last_translate_error = None
            self._last_activity_at = time.time()

    def note_translate_failure(self, message: str = ''):
        with self._lock:
            self._translate_failed += 1
            self._last_translate_error = message
            self._last_activity_at = time.time()

    def snapshot(self, queue_pending: int = 0, watch_pending: int = 0, work_pending: int = 0) -> dict:
        with self._lock:
            stage = self._stage
            if stage in STAGE_ORDER:
                percent = int((STAGE_ORDER.index(stage) + 1) / len(STAGE_ORDER) * 100)
            elif self._busy:
                percent = 50
            else:
                percent = 0
            return {
                'busy': self._busy,
                'stage': stage,
                'stage_label': STAGE_LABELS.get(stage, stage),
                'current_file': self._current_file,
                'percent': percent,
                'started_at': self._started_at,
                'elapsed_seconds': round(time.time() - self._started_at, 1) if self._started_at else None,
                'last_activity_at': self._last_activity_at,
                'queue_pending': queue_pending,
                'watch_pending': watch_pending,
                'work_pending': work_pending,
                'pending_total': queue_pending + watch_pending,
                'completed': self._completed,
                'failed': self._failed,
                'last_error': self._last_error,
                'translate_failed': self._translate_failed,
                'last_translate_error': self._last_translate_error,
                'recent': list(self._recent),
            }


STATUS = ProcessingStatus()
