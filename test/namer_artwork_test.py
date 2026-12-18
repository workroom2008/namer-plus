import hashlib
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from namer.artwork import ensure_artwork


def _gradient(path: Path, size, vertical=True):
    img = Image.new('RGB', size)
    draw = ImageDraw.Draw(img)
    length = size[1] if vertical else size[0]
    for i in range(length):
        color = (int(255 * i / max(length - 1, 1)), 80, 200 - int(150 * i / max(length - 1, 1)))
        if vertical:
            draw.line([(0, i), (size[0], i)], fill=color)
        else:
            draw.line([(i, 0), (i, size[1])], fill=color)
    img.save(path, 'JPEG', quality=92)
    return path


def _size(path: Path):
    with Image.open(path) as img:
        return img.size


def _md5(path: Path):
    return hashlib.md5(path.read_bytes()).hexdigest()


class ArtworkTest(unittest.TestCase):
    def _assert_three(self, directory: Path):
        poster = directory / 'poster.jpg'
        fanart = directory / 'fanart.jpg'
        thumb = directory / 'thumb.jpg'
        for path in (poster, fanart, thumb):
            self.assertTrue(path.exists(), path)
        pw, ph = _size(poster)
        fw, fh = _size(fanart)
        tw, th = _size(thumb)
        self.assertLess(pw, ph, 'poster 必须是竖版')
        self.assertGreater(fw, fh, 'fanart 必须是横版')
        self.assertGreater(tw, th, 'thumb 必须是横版')
        self.assertEqual(len({_md5(poster), _md5(fanart), _md5(thumb)}), 3, '三图必须互不相同')

    def test_vertical_background_becomes_landscape_fanart_and_thumb(self):
        """TPDB background 返回竖图时，fanart/thumb 仍裁成横版且与 poster 不同。"""
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            video = directory / 'movie.mp4'
            video.write_bytes(b'video')
            poster = _gradient(directory / 'poster.jpg', (760, 1080))
            background = _gradient(directory / 'fanart.jpg', (1055, 1500))
            ensure_artwork(video, poster, background)
            self._assert_three(directory)

    def test_only_poster_fallback_crops_by_orientation(self):
        """只有竖版 poster 时，fanart/thumb 按横版方向裁剪兜底，不原样复制。"""
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            video = directory / 'movie.mp4'
            video.write_bytes(b'video')
            poster = _gradient(directory / 'poster.jpg', (1000, 1500))
            ensure_artwork(video, poster, None)
            self._assert_three(directory)

    def test_only_background_fallback_crops_poster_vertical(self):
        """只有横版 background 时，poster 裁成竖版，fanart/thumb 横版且不同。"""
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            video = directory / 'movie.mp4'
            video.write_bytes(b'video')
            background = _gradient(directory / 'fanart.jpg', (1500, 1000), vertical=False)
            ensure_artwork(video, None, background)
            self._assert_three(directory)

    def test_dual_image_poster_from_background_fanart_from_back(self):
        """双图：poster 用 background 竖版，fanart/thumb 用 background_back，画面源不同。"""
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            video = directory / 'movie.mp4'
            video.write_bytes(b'video')
            Image.new('RGB', (500, 750), (220, 30, 30)).save(directory / 'poster.jpg')
            Image.new('RGB', (1055, 1500), (220, 30, 30)).save(directory / 'fanart.jpg')
            back = directory / '.fanart-back.jpg'
            Image.new('RGB', (1071, 1500), (30, 30, 220)).save(back)
            ensure_artwork(video, directory / 'poster.jpg', directory / 'fanart.jpg', back=back)
            self._assert_three(directory)
            with Image.open(directory / 'poster.jpg') as img:
                r, g, b = img.convert('RGB').getpixel((img.width // 2, img.height // 2))
            self.assertGreater(r, b, 'poster 应来自 background（红）')
            for name in ('fanart.jpg', 'thumb.jpg'):
                with Image.open(directory / name) as img:
                    r, g, b = img.convert('RGB').getpixel((img.width // 2, img.height // 2))
                self.assertGreater(b, r, f'{name} 应来自 background_back（蓝）')


if __name__ == '__main__':
    unittest.main()
