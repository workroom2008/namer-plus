"""
Fully test namer.py
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from loguru import logger
from mutagen.mp4 import MP4

from namer.configuration import NamerConfig
from namer.configuration_utils import to_ini
from namer.command import Command, DuplicateFileError, make_command, move_to_final_location
from namer.comparison_results import LookedUpFileInfo
from namer.metadataapi import get_named_image
from namer.namer import check_arguments, main, process_file, set_permissions
from test import utils
from test.utils import new_ea, sample_config, validate_mp4_tags, environment, FakeTPDB


class UnitTestAsTheDefaultExecution(unittest.TestCase):
    """
    Always test first.
    """

    def __init__(self, method_name='runTest'):
        super().__init__(method_name)

        if not utils.is_debugging():
            logger.remove()

    def test_check_arguments(self):
        """
        verify file system checks
        """
        with tempfile.TemporaryDirectory(prefix='test') as tmpdir:
            temp_dir = Path(tmpdir)
            target_dir = temp_dir / 'path/'
            file = temp_dir / 'file'
            config = temp_dir / 'config'
            error = check_arguments(dir_to_process=target_dir, file_to_process=file, config_override=config)
            self.assertTrue(error)
            target_dir.mkdir()
            file.write_text('test')
            config.write_text('test')
            error = check_arguments(dir_to_process=target_dir, file_to_process=file, config_override=config)
            self.assertFalse(error)

    def test_writing_metadata_file(self: unittest.TestCase):
        """
        test namer main method renames and tags in place when -f (video file) is passed
        """
        with environment() as (temp_dir, fake_tpdb, config):
            targets = [new_ea(temp_dir, use_dir=False)]
            main(['-f', str(targets[0].file), '-c', str(config.config_file)])
            output = MP4(targets[0].get_file().parent / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!.mp4')
            self.assertEqual(output.get('\xa9nam'), ['Carmela Clutch: Fabulous Anal 3-Way!'])

    def test_writing_metadata_dir(self: unittest.TestCase):
        """
        test namer main method renames and tags in place when -d (directory) is passed
        """
        with environment() as (temp_dir, fake_tpdb, config):
            targets = [new_ea(temp_dir, use_dir=True)]
            main(['-d', str(targets[0].get_file().parent), '-c', str(config.config_file)])
            output = MP4(targets[0].get_file().parent.parent / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!' / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!.mp4')
            self.assertEqual(output.get('\xa9nam'), ['Carmela Clutch: Fabulous Anal 3-Way!'])

    def test_writing_metadata_all_dirs(self: unittest.TestCase):
        """
        Test multiple directories are processed when -d (directory) and -m are passed.
        Process all subdirs of -d.
        """
        config = sample_config()
        config.duplicate_policy = 'rename'
        with environment(config) as (temp_dir, fake_tpdb, config):
            temp_dir: Path
            fake_tpdb: FakeTPDB
            config: NamerConfig
            targets = [
                new_ea(temp_dir, use_dir=True, post_stem='1'),
                new_ea(temp_dir, use_dir=True, post_stem='2'),
            ]
            main(['-d', str(targets[0].get_file().parent.parent), '-m', '-c', str(config.config_file)])
            output = MP4(targets[0].get_file().parent.parent / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!' / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!.mp4')
            self.assertEqual(output.get('\xa9nam'), ['Carmela Clutch: Fabulous Anal 3-Way!'])
            output = MP4(targets[1].get_file().parent.parent / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!' / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!(1).mp4')
            self.assertEqual(output.get('\xa9nam'), ['Carmela Clutch: Fabulous Anal 3-Way!'])

    def test_writing_metadata_from_nfo(self):
        """
        Test renaming and writing a movie's metadata from a nfo file.
        """
        config = sample_config()
        config.enabled_tagging = True
        config.enabled_poster = True
        config.write_nfo = False
        config.translate_mode = 'none'
        config.min_file_size = 0
        with tempfile.TemporaryDirectory(prefix='test') as tmpdir:
            current = Path(__file__).resolve().parent
            temp_dir = Path(tmpdir)
            nfo_file = current / 'ea.nfo'
            mp4_file = current / 'Site.22.01.01.painful.pun.XXX.720p.xpost.mp4'
            poster_file = current / 'poster.png'
            target_nfo_file = temp_dir / 'ea.nfo'
            target_mp4_file = temp_dir / 'ea.mp4'
            target_poster_file = temp_dir / 'poster.png'
            shutil.copy(mp4_file, target_mp4_file)
            shutil.copy(nfo_file, target_nfo_file)
            shutil.copy(poster_file, target_poster_file)

            cfg_file = temp_dir / 'test_namer.cfg'
            with open(cfg_file, 'w') as file:
                content = to_ini(config)
                file.write(content)

            main(['-f', str(target_mp4_file), '-i', '-c', str(cfg_file)])
            output = MP4(target_mp4_file.parent / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!.mp4')
            self.assertEqual(output.get('\xa9nam'), ['Carmela Clutch: Fabulous Anal 3-Way!'])

    def test_writing_metadata_all_dirs_files(self):
        """
        Test multiple directories are processed when -d (directory) and -m are passed.
        Process all sub-dirs of -d.
        """
        config = sample_config()
        config.duplicate_policy = 'rename'
        with environment(config) as (temp_dir, fake_tpdb, config):
            targets = [new_ea(temp_dir, use_dir=False, post_stem='1'), new_ea(temp_dir, use_dir=False, post_stem='2')]
            main(['-d', str(targets[0].get_file().parent), '-m', '-c', str(config.config_file)])
            output1 = targets[0].get_file().parent / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!.mp4'
            validate_mp4_tags(self, output1)
            output2 = targets[1].get_file().parent / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!(1).mp4'
            validate_mp4_tags(self, output2)

    def _number_info(self):
        info = LookedUpFileInfo()
        info.site = 'Dorcel Club'
        info.date = '2023-07-24'
        info.name = 'Scene'
        info.original_parsed_filename.extension = 'mp4'
        return info

    def test_subtitle_follow_file_and_dir(self):
        """同 stem 字幕（含 .chs/.eng 中缀）随视频改同名；无关字幕不动；目录输入也处理。"""
        with tempfile.TemporaryDirectory(prefix='test') as tmpdir:
            temp_dir = Path(tmpdir)
            config = sample_config()
            config.translate_mode = 'none'
            config.dest_dir = temp_dir / 'dest'
            config.dest_dir.mkdir()
            config.failed_dir = temp_dir / 'failed'
            config.failed_dir.mkdir()

            source_dir = temp_dir / 'in'
            source_dir.mkdir()
            video = source_dir / 'movie.mp4'
            video.write_bytes(b'video')
            (source_dir / 'movie.chs.srt').write_text('chs', encoding='utf-8')
            (source_dir / 'movie.srt').write_text('plain', encoding='utf-8')
            (source_dir / 'movie.eng.ass').write_text('eng', encoding='utf-8')
            (source_dir / 'other.srt').write_text('other', encoding='utf-8')

            command = Command()
            command.input_file = video
            command.target_movie_file = video
            command.target_directory = None
            command.inplace = False
            command.config = config
            output = move_to_final_location(command, self._number_info())

            dest = config.dest_dir / 'Dorcel Club - 2023-07-24 - Scene'
            self.assertEqual(output.target_movie_file, dest / 'Dorcel Club - 2023-07-24 - Scene.mp4')
            self.assertEqual((dest / 'Dorcel Club - 2023-07-24 - Scene.chs.srt').read_text(encoding='utf-8'), 'chs')
            self.assertEqual((dest / 'Dorcel Club - 2023-07-24 - Scene.srt').read_text(encoding='utf-8'), 'plain')
            self.assertEqual((dest / 'Dorcel Club - 2023-07-24 - Scene.eng.ass').read_text(encoding='utf-8'), 'eng')
            self.assertTrue((source_dir / 'other.srt').exists())

            # 目录输入：字幕在目录根部、视频在子目录，也要跟随改名。
            config.dest_dir = temp_dir / 'dest2'
            config.dest_dir.mkdir()
            input_dir = temp_dir / 'input-dir'
            (input_dir / 'sub').mkdir(parents=True)
            dir_video = input_dir / 'sub' / 'clip.mp4'
            dir_video.write_bytes(b'video2')
            (input_dir / 'clip.cht.vtt').write_text('cht', encoding='utf-8')
            command = Command()
            command.input_file = input_dir
            command.target_movie_file = dir_video
            command.target_directory = input_dir
            command.inplace = False
            command.config = config
            move_to_final_location(command, self._number_info())
            dest2 = config.dest_dir / 'Dorcel Club - 2023-07-24 - Scene'
            self.assertTrue((dest2 / 'Dorcel Club - 2023-07-24 - Scene.mp4').exists())
            self.assertEqual((dest2 / 'Dorcel Club - 2023-07-24 - Scene.cht.vtt').read_text(encoding='utf-8'), 'cht')

    def test_duplicate_skip_move_to_final(self):
        """duplicate_policy=skip 时目标已存在抛 DuplicateFileError，不覆盖不删源文件。"""
        with tempfile.TemporaryDirectory(prefix='test') as tmpdir:
            temp_dir = Path(tmpdir)
            config = sample_config()
            config.translate_mode = 'none'
            config.dest_dir = temp_dir / 'dest'
            existing_dir = config.dest_dir / 'Dorcel Club - 2023-07-24 - Scene'
            existing_dir.mkdir(parents=True)
            existing = existing_dir / 'Dorcel Club - 2023-07-24 - Scene.mkv'
            existing.write_bytes(b'existing')
            source = temp_dir / 'movie.mp4'
            source.write_bytes(b'new')

            command = Command()
            command.input_file = source
            command.target_movie_file = source
            command.target_directory = None
            command.inplace = False
            command.config = config
            with self.assertRaises(DuplicateFileError):
                move_to_final_location(command, self._number_info())
            self.assertEqual(source.read_bytes(), b'new')
            self.assertEqual(existing.read_bytes(), b'existing')

    def test_duplicate_skip_process_file_to_failed(self):
        """重复时 process_file 把源文件与字幕移到 failed 并写失败日志，dest 原文件不动。"""
        with environment() as (temp_dir, _fake_tpdb, config):
            existing_dir = config.dest_dir / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!'
            existing_dir.mkdir(parents=True)
            existing = existing_dir / 'Evil Angel - 2022-01-03 - Carmela Clutch Fabulous Anal 3-Way!.mp4'
            existing.write_bytes(b'existing')
            target = new_ea(temp_dir, use_dir=False)
            subtitle = target.get_file().parent / (target.get_file().stem + '.chs.srt')
            subtitle.write_text('chs', encoding='utf-8')

            command = make_command(target.get_file(), config)
            self.assertIsNotNone(command)
            result = process_file(command)
            self.assertIsNone(result)
            self.assertEqual(existing.read_bytes(), b'existing')
            failed_file = config.failed_dir / target.get_file().name
            self.assertTrue(failed_file.exists())
            self.assertTrue((config.failed_dir / (target.get_file().stem + '.chs.srt')).exists())
            self.assertTrue((config.failed_dir / (target.get_file().stem + '_namer.json.gz')).exists())

    def test_get_named_image_jpeg_conversion(self):
        """固定名图片：本地 RGBA png / webp 转成 poster.jpg（jpeg）。"""
        from PIL import Image

        with tempfile.TemporaryDirectory(prefix='test') as tmpdir:
            temp_dir = Path(tmpdir)
            config = sample_config()
            video = temp_dir / 'Dorcel Club - 2023-07-24 - Scene.mp4'
            video.write_bytes(b'video')
            source = temp_dir / 'source.png'
            Image.new('RGBA', (10, 10), (255, 0, 0, 128)).save(source)
            poster = get_named_image('source.png', 'poster.jpg', video, config)
            self.assertEqual(poster, temp_dir / 'poster.jpg')
            with Image.open(poster) as img:
                self.assertEqual(img.format, 'JPEG')
                self.assertEqual(img.mode, 'RGB')

            webp_source = temp_dir / 'source.webp'
            Image.new('RGB', (10, 10), (0, 255, 0)).save(webp_source, 'WEBP')
            fanart = get_named_image('source.webp', 'fanart.jpg', video, config)
            self.assertEqual(fanart, temp_dir / 'fanart.jpg')
            with Image.open(fanart) as img:
                self.assertEqual(img.format, 'JPEG')

    def test_set_permissions(self):
        """
        Test set permissions
        """
        with tempfile.TemporaryDirectory(prefix='test') as tmpdir:
            path = Path(tmpdir)
            test_file = path / 'test_file.txt'
            test_file.write_text('test')
            test_dir = path / 'test_dir'
            test_dir.mkdir()
            config = sample_config()
            if hasattr(os, 'getgroups'):
                config.set_gid = None if len(os.getgroups()) == 0 else os.getgroups()[0]
            if hasattr(os, 'getuid'):
                config.set_uid = os.getuid()
            config.set_dir_permissions = 777
            config.set_file_permissions = 666
            set_permissions(test_file, config)
            self.assertTrue(os.access(test_file, os.R_OK))
            config.set_file_permissions = None
            set_permissions(test_file, config)
            self.assertTrue(os.access(test_file, os.R_OK))
            set_permissions(test_dir, config)
            self.assertTrue(os.access(test_dir, os.R_OK))
            set_permissions(None, config)


if __name__ == '__main__':
    unittest.main()
