"""
Test namer_types.py
"""

import os
import sys
import unittest
from pathlib import Path

from loguru import logger

from namer.configuration import NamerConfig
from namer.configuration_utils import verify_configuration
from namer.name_formatter import PartialFormatter
from namer.comparison_results import LookedUpFileInfo, Performer
from test import utils


class UnitTestAsTheDefaultExecution(unittest.TestCase):
    """
    Always test first.
    """

    def __init__(self, method_name='runTest'):
        super().__init__(method_name)

        if not utils.is_debugging():
            logger.remove()

    def test_performer(self):
        """
        Test performer __str__
        """
        self.assertEqual(str(Performer(None, None)), 'Unknown')
        self.assertEqual(str(Performer('Name', None)), 'Name')
        self.assertEqual(str(Performer(None, disambiguation='Disambiguation')), 'Unknown (Disambiguation)')
        self.assertEqual(str(Performer('Name', disambiguation='Disambiguation')), 'Name (Disambiguation)')

    def test_default_no_config(self):
        """
        verify the default values of NamerConfig
        """
        config = NamerConfig()
        self.assertEqual(config.del_other_files, False)
        self.assertEqual(config.inplace_name, '{title_year}.{ext}')
        self.assertEqual(config.new_relative_path_name, '{title_year}/{title_year}.{ext}')
        self.assertEqual(config.write_nfo, True)
        self.assertEqual(config.enabled_poster, True)
        self.assertEqual(config.download_type, ['poster', 'background'])
        self.assertEqual(config.image_format, 'jpeg')
        self.assertEqual(config.subtitle_follow, True)
        self.assertEqual(config.subtitle_extensions, ['srt', 'ass', 'ssa', 'vtt', 'sub'])
        self.assertEqual(config.duplicate_policy, 'skip')
        self.assertEqual(config.download_performer_images, False)
        self.assertEqual(config.download_trailer, False)
        self.assertEqual(config.enabled_tagging, False)
        self.assertEqual(config.write_namer_log, False)
        self.assertEqual(config.enable_metadataapi_genres, True)
        self.assertEqual(config.default_genre, 'Adult')
        self.assertFalse(hasattr(config, 'dest_dir'))
        self.assertFalse(hasattr(config, 'failed_dir'))
        self.assertEqual(config.min_file_size, 300)
        self.assertEqual(config.language, None)
        if sys.platform != 'win32':
            self.assertEqual(config.set_uid, os.getuid())
            self.assertEqual(config.set_gid, os.getgid())
            self.assertEqual(config.set_dir_permissions, 775)
            self.assertEqual(config.set_file_permissions, 664)

    def test_number_and_short_date(self):
        """number = 站点去空格 + '.' + YY.MM.DD；无日期时只有站点。"""
        config = utils.sample_config()
        info = LookedUpFileInfo()
        info.site = 'Dorcel Club'
        info.date = '2023-07-24'
        info.name = 'Scene Title'
        info.original_name = 'Scene Title'
        info.original_parsed_filename.extension = 'mp4'
        self.assertEqual(info.short_date, '23.07.24')
        self.assertEqual(info.number, 'DorcelClub.23.07.24')
        self.assertEqual(info.display_date, '2023-07-24')
        self.assertEqual(info.tpdb_name, 'Dorcel Club - 2023-07-24 - Scene Title')
        self.assertEqual(info.title_year, 'Scene Title (2023)')
        self.assertEqual(info.new_file_name(config.inplace_name, config), 'Scene Title (2023).mp4')
        self.assertEqual(info.new_file_name(config.new_relative_path_name, config), 'Scene Title (2023)/Scene Title (2023).mp4')
        self.assertEqual(info.as_dict(config)['number'], 'DorcelClub.23.07.24')
        self.assertEqual(info.as_dict(config)['short_date'], '23.07.24')
        self.assertEqual(info.as_dict(config)['tpdb_name'], 'Dorcel Club - 2023-07-24 - Scene Title')

        # 电影只有年份（TPDB 日期为 YYYY-01-01）时只写年份，不补假日期。
        from namer.comparison_results import SceneType
        info.type = SceneType.MOVIE
        info.date = '2023-01-01'
        info.name = 'My Sex Chronicles'
        info.original_name = 'My Sex Chronicles'
        self.assertEqual(info.display_date, '2023')
        self.assertEqual(info.tpdb_name, 'Dorcel Club - 2023 - My Sex Chronicles')
        self.assertEqual(info.title_year, 'My Sex Chronicles (2023)')
        self.assertEqual(info.new_file_name(config.inplace_name, config), 'My Sex Chronicles (2023).mp4')

        info.type = SceneType.SCENE
        info.date = None
        info.name = None
        info.original_name = None
        self.assertIsNone(info.short_date)
        self.assertEqual(info.number, 'DorcelClub')
        self.assertIsNone(info.title_year)
        self.assertEqual(info.new_file_name(config.inplace_name, config), '.mp4')

    def test_formatter(self):
        """
        Verify that partial formatter can handle missing fields gracefully,
        and it's prefix, postfix, and infix capabilities work.
        """
        bad_fmt = '---'
        fmt = PartialFormatter(missing='', bad_fmt=bad_fmt)
        name = fmt.format('{name}{act: 1p}', name='scene1', act='act1')
        self.assertEqual(name, 'scene1 act1')
        name = fmt.format('{name}{act: 1p}', name='scene1', act=None)
        self.assertEqual(name, 'scene1')

        name = fmt.format('{name}{act: 1s}', name='scene1', act='act1')
        self.assertEqual(name, 'scene1act1 ')
        name = fmt.format('{name}{act: 1s}', name='scene1', act=None)
        self.assertEqual(name, 'scene1')

        name = fmt.format('{name}{act: 1i}', name='scene1', act='act1')
        self.assertEqual(name, 'scene1 act1 ')
        name = fmt.format('{name}{act: 1i}', name='scene1', act=None)
        self.assertEqual(name, 'scene1')

        name = fmt.format('{name}{act:_1i}', name='scene1', act='act1')
        self.assertEqual(name, 'scene1_act1_')

        name = fmt.format('{name}{act: >10}', name='scene1', act='act1')
        self.assertEqual(name, 'scene1      act1')

        name = fmt.format('{name:|title}{act:|upper}', name='scene1', act='act1')
        self.assertEqual(name, 'Scene1ACT1')

        with self.assertRaises(Exception) as error1:
            name = fmt.format('{name1}{act: >10}', name='scene1', act='act1')
            self.assertEqual(name, 'scene1      act1')
        self.assertTrue('name1' in str(error1.exception))
        self.assertTrue('all_performers' in str(error1.exception))

        self.assertEqual(fmt.format_field(format_spec='adsfadsf', value='fmt'), bad_fmt)

        with self.assertRaises(Exception) as error2:
            fmt1 = PartialFormatter(missing='', bad_fmt=None)  # type: ignore
            fmt1.format_field(format_spec='adsfadsf', value='fmt')
        self.assertTrue('Invalid format specifier' in str(error2.exception))

    def test_jinja_default_for_empty_fields(self):
        """Default filters should handle empty values without changing other filters."""
        fmt = PartialFormatter(missing='')
        template = "{performers:|default('UNKNOWN PERFORMER', true)}/{name}"

        self.assertEqual(
            fmt.format(template, performers=None, name='Scene'),
            'UNKNOWN PERFORMER/Scene',
        )
        self.assertEqual(
            fmt.format(template, performers='', name='Scene'),
            'UNKNOWN PERFORMER/Scene',
        )
        self.assertEqual(
            fmt.format(template, performers='Jane Doe', name='Scene'),
            'Jane Doe/Scene',
        )
        self.assertEqual(fmt.format('{name}', name=None), '')
        self.assertEqual(fmt.format('{name:|upper}', name=None), '')
        self.assertEqual(fmt.format('{name:|upper}', name='Scene'), 'SCENE')
        self.assertEqual(fmt.format('{name: 1p}', name=None), '')

    def test_config_verification(self):
        """
        Verify config verification.
        """
        config = NamerConfig()
        success = verify_configuration(config, PartialFormatter())
        self.assertEqual(success, True)

        config = NamerConfig()
        config.watch_dir = Path('/not/a/real/path')
        success = verify_configuration(config, PartialFormatter())
        self.assertEqual(success, False)

        config = NamerConfig()
        config.work_dir = Path('/not/a/real/path')
        success = verify_configuration(config, PartialFormatter())
        self.assertEqual(success, False)

        config = NamerConfig()
        config.failed_dir = Path('/not/a/real/path')
        success = verify_configuration(config, PartialFormatter())
        self.assertEqual(success, False)

        config = NamerConfig()
        config.inplace_name = '{sitesadf} - {date}'
        success = verify_configuration(config, PartialFormatter())
        self.assertEqual(success, False)

        config1 = NamerConfig()
        config1.new_relative_path_name = '{whahha}/{site} - {date}'
        success = verify_configuration(config, PartialFormatter())
        self.assertEqual(success, False)


if __name__ == '__main__':
    unittest.main()
