import hashlib
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from namer.artwork import ensure_artwork


def _size(path: Path):
    with Image.open(path) as img:
        return img.size


def _md5(path: Path):
    return hashlib.md5(path.read_bytes()).hexdigest()


class ArtworkTest(unittest.TestCase):
    def test_dual_image_original_sizes_unchanged_no_crop(self):
        """双图原样保存：poster=background 原图，fanart/thumb=background_back 原图，不裁切不缩放。"""
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            video = directory / 'movie.mp4'
            video.write_bytes(b'video')
            Image.new('RGB', (357, 500), (220, 30, 30)).save(directory / 'poster.jpg')
            Image.new('RGB', (357, 500), (220, 30, 30)).save(directory / 'fanart.jpg')
            back = directory / '.fanart-back.jpg'
            Image.new('RGB', (1071, 1500), (30, 30, 220)).save(back)
            ensure_artwork(video, directory / 'poster.jpg', directory / 'fanart.jpg', back=back)
            self.assertEqual(_size(directory / 'poster.jpg'), (357, 500), 'poster 尺寸必须原样')
            self.assertEqual(_size(directory / 'fanart.jpg'), (1071, 1500), 'fanart 尺寸必须原样')
            self.assertEqual(_size(directory / 'thumb.jpg'), (1071, 1500), 'thumb 尺寸必须原样')
            self.assertNotEqual(_md5(directory / 'poster.jpg'), _md5(directory / 'fanart.jpg'), 'poster 与 fanart 不同源')
            self.assertEqual(_md5(directory / 'fanart.jpg'), _md5(directory / 'thumb.jpg'), 'thumb 与 fanart 同源原图')
            with Image.open(directory / 'poster.jpg') as img:
                r, g, b = img.convert('RGB').getpixel((img.width // 2, img.height // 2))
            self.assertGreater(r, b, 'poster 应来自 background（红）')
            with Image.open(directory / 'fanart.jpg') as img:
                r, g, b = img.convert('RGB').getpixel((img.width // 2, img.height // 2))
            self.assertGreater(b, r, 'fanart 应来自 background_back（蓝）')

    def test_no_back_falls_back_to_background_original(self):
        """缺 background_back 时 fanart/thumb 回退 background 原图，尺寸不变。"""
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            video = directory / 'movie.mp4'
            video.write_bytes(b'video')
            Image.new('RGB', (1055, 1500), (10, 200, 10)).save(directory / 'poster.jpg')
            Image.new('RGB', (1055, 1500), (10, 200, 10)).save(directory / 'fanart.jpg')
            ensure_artwork(video, directory / 'poster.jpg', directory / 'fanart.jpg')
            for name in ('poster.jpg', 'fanart.jpg', 'thumb.jpg'):
                self.assertEqual(_size(directory / name), (1055, 1500), f'{name} 尺寸必须原样')


if __name__ == '__main__':
    unittest.main()
