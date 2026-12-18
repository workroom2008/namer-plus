"""三图原样保存：poster=TPDB background 原图，fanart/thumb=background_back 原图（movie 缺失时为场景图原图，来源链见 metadataapi）。

用户明确要求不裁切、不缩放：竖版海报原图本身即 Emby 标准图。
只做格式转换（统一转 JPEG，不改尺寸与比例）。两者都缺时
fanart/thumb 回退 background 原图。
"""

from pathlib import Path
from typing import Optional, Tuple

from loguru import logger
from PIL import Image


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


def _save_original(img: Image.Image, dest: Path) -> Path:
    """原样保存：不裁切、不缩放，只转 JPEG。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, 'JPEG', quality=92)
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
    """poster 用 background 原图，fanart/thumb 用 background_back 原图，全部不裁切。

    源图先读入内存再写回，避免同源文件互相覆盖。缺 back 时 fanart/thumb
    回退 background 原图；缺 background 时 poster 回退 back 原图。
    """
    poster_img = _load_rgb(poster)
    background_img = _load_rgb(background)
    back_img = _load_rgb(back)
    if poster_img is None and background_img is None and back_img is None:
        return poster, background, None

    directory = video_file.parent
    poster_out = background_out = thumb_out = None
    try:
        if want_poster:
            source = poster_img or background_img or back_img
            poster_out = _save_original(source, directory / 'poster.jpg')
        if want_fanart:
            source = back_img or background_img or poster_img
            background_out = _save_original(source, directory / 'fanart.jpg')
        if want_thumb:
            source = back_img or background_img or poster_img
            thumb_out = _save_original(source, directory / 'thumb.jpg')
    except Exception as error:  # noqa: BLE001 - 图片处理失败不阻塞整理
        logger.error('三图保存失败 {}：{}', video_file, error)
        return poster, background, thumb_out
    return poster_out, background_out, thumb_out
