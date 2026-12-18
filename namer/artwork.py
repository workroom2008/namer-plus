"""三图方向规范化：poster 竖版、fanart 横版背景、thumb 横版缩略。

TPDB 的 background 在电影类条目上可能返回竖版大图，poster 与 background
也可能同源。无论源图方向如何，落盘前都按目标比例居中裁剪，保证：
poster 为 2:3 竖版，fanart 为 3:2 横版，thumb 为 16:9 横版，
且三张文件互不相同（裁剪比例/焦点/尺寸不同）。
"""

from pathlib import Path
from typing import Optional, Tuple

from loguru import logger
from PIL import Image

# (目标宽高比, 最大尺寸, 裁剪焦点 y 比例)
POSTER_SPEC = (2 / 3, (1000, 1500), 0.5)
FANART_SPEC = (3 / 2, (1500, 1000), 0.5)
THUMB_SPEC = (16 / 9, (800, 450), 0.35)


def _load_rgb(path: Optional[Path]) -> Optional[Image.Image]:
    if not path or not Path(path).exists():
        return None
    try:
        with Image.open(path) as img:
            img.load()
            if img.mode in ('RGBA', 'LA', 'PA') or (img.mode == 'P' and 'transparency' in img.info):
                rgba = img.convert('RGBA')
                background = Image.new('RGB', rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.split()[-1])
                return background
            return img.convert('RGB')
    except Exception as error:  # noqa: BLE001 - 图片损坏不阻塞整理
        logger.error('图片读取失败 {}：{}', path, error)
        return None


def crop_to_ratio(img: Image.Image, ratio: float, focus_y: float = 0.5) -> Image.Image:
    """按目标宽高比裁剪；横图裁宽、竖图裁高，focus_y 控制竖向焦点。"""
    width, height = img.size
    current = width / height if height else ratio
    if abs(current - ratio) < 0.01:
        return img.copy()
    if current > ratio:
        new_width = max(1, int(height * ratio))
        left = (width - new_width) // 2
        return img.crop((left, 0, left + new_width, height))
    new_height = max(1, int(width / ratio))
    top = int((height - new_height) * min(max(focus_y, 0.0), 1.0))
    return img.crop((0, top, width, top + new_height))


def _save(img: Image.Image, dest: Path, spec) -> Path:
    ratio, max_size, focus_y = spec
    out = crop_to_ratio(img, ratio, focus_y)
    out.thumbnail(max_size, Image.LANCZOS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    out.save(dest, 'JPEG', quality=90)
    return dest


def ensure_artwork(
    video_file: Path,
    poster: Optional[Path],
    background: Optional[Path],
    back: Optional[Path] = None,
    want_poster: bool = True,
    want_fanart: bool = True,
    want_thumb: bool = True,
) -> Tuple[Optional[Path], Optional[Path], Optional[Path]]:
    """把已下载的 poster/background 规范化为方向正确的三图。

    源图先全部读入内存再写回，避免 poster/fanart 同源或互相覆盖时串图。
    任一源缺失时用另一张按目标方向裁剪兜底，绝不原样复制竖图充当横图。
    """
    poster_img = _load_rgb(poster)
    background_img = _load_rgb(background)
    back_img = _load_rgb(back)
    if poster_img is None and background_img is None and back_img is None:
        return poster, background, None

    directory = video_file.parent
    poster_out = background_out = thumb_out = None
    try:
        # 双图：poster 用 background（竖版海报），fanart/thumb 优先 background_back 大图，
        # 与 poster 不同画面；缺 back 时回退 background/poster 单图裁剪。
        if want_poster:
            source = poster_img or background_img or back_img
            poster_out = _save(source, directory / 'poster.jpg', POSTER_SPEC)
        if want_fanart:
            source = back_img or background_img or poster_img
            background_out = _save(source, directory / 'fanart.jpg', FANART_SPEC)
        if want_thumb:
            source = back_img or background_img or poster_img
            thumb_out = _save(source, directory / 'thumb.jpg', THUMB_SPEC)
    except Exception as error:  # noqa: BLE001 - 图片处理失败不阻塞整理
        logger.error('三图规范化失败 {}：{}', video_file, error)
        return poster, background, thumb_out
    return poster_out, background_out, thumb_out
