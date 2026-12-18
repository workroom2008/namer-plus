"""
Reads movie.xml of Emby/Jellyfin format in to a LookedUpFileInfo, allowing the metadata to be written in to video
files, or used in renaming the video file (currently only mp4s).
写入的 nfo：TPDB 命名标题、原标题、译后简介（只保留译文）、固定名图片、tag/genre 不整表双写。
"""

import tempfile
import unittest
from pathlib import Path
from shutil import copytree
from xml.dom.minidom import parseString

from loguru import logger

from namer.comparison_results import LookedUpFileInfo, Performer
from namer.fileinfo import parse_file_name
from namer.metadataapi import match
from namer.moviexml import parse_movie_xml_file, write_movie_xml_file
from test import utils
from test.utils import environment


def _texts(root, name):
    return [node.childNodes[0].data for node in root.getElementsByTagName(name) if node.childNodes]


def _text(root, name):
    values = _texts(root, name)
    return values[0] if values else None


class UnitTestAsTheDefaultExecution(unittest.TestCase):
    """
    Always test first.
    """

    def __init__(self, method_name='runTest'):
        super().__init__(method_name)

        if not utils.is_debugging():
            logger.remove()

    def test_parsing_xml_metadata(self):
        """
        verify tag in place functions.
        """

        with tempfile.TemporaryDirectory(prefix='test') as tmpdir:
            temp_dir = Path(tmpdir)
            copytree(Path(__file__).resolve().parent, temp_dir / 'test')
            xml_file = temp_dir / 'test' / 'ea.nfo'
            info = parse_movie_xml_file(xml_file)
            self.assertEqual(info.site, 'Evil Angel')
            self.assertEqual(info.date, '2022-01-03')
            self.assertIsNotNone(info.description)
            if info.description is not None:
                self.assertIn('Cute brunette Carmela Clutch positions her', info.description)
            self.assertEqual(info.look_up_site_id, 'https://www.evilangel.com/en/video/0/198543/')
            self.assertEqual(info.uuid, '1678283')
            self.assertEqual(info.name, 'Carmela Clutch: Fabulous Anal 3-Way!')
            self.assertEqual(info.original_name, 'Carmela Clutch: Fabulous Anal 3-Way!')
            self.assertIn('Deep Throat', info.tags)
            expected_performers = [Performer('Carmela Clutch', 'Female'), Performer('Francesca Le', 'Female'), Performer('Mark Wood', 'Male')]
            self.assertListEqual(info.performers, expected_performers)

    def test_writing_xml_metadata_mdcng_fields(self):
        """
        nfo 全字段：TPDB 命名标题、NC-17、set/series、片商、固定名图片、tag/genre 收敛去重。
        """
        with environment() as (_path, fake_tpdb, config):
            self.assertTrue(config.enable_metadataapi_genres)
            name = parse_file_name('EvilAngel.22.01.03.Carmela.Clutch.Fabulous.Anal.3-Way.XXX.mp4', config)
            results = match(name, config)
            self.assertEqual(len(results.results), 1)
            result = results.results[0]
            result.looked_up.resolution = 2160
            output = write_movie_xml_file(result.looked_up, config)
            root = parseString(output.encode('UTF-8'))

            self.assertEqual(_text(root, 'title'), 'Carmela Clutch: Fabulous Anal 3-Way! (2022)')
            self.assertEqual(_text(root, 'originaltitle'), 'Carmela Clutch: Fabulous Anal 3-Way!')
            self.assertEqual(_text(root, 'sorttitle'), 'Carmela Clutch: Fabulous Anal 3-Way!')
            self.assertEqual(_text(root, 'tagline'), '发行日期: 2022-01-03')
            self.assertEqual(_text(root, 'customrating'), 'NC-17')
            self.assertEqual(_text(root, 'mpaa'), 'NC-17')
            # 男性 Mark Wood 不进 set，只留女性 + 站点。
            self.assertEqual([s.getElementsByTagName('name')[0].firstChild.data for s in root.getElementsByTagName('set')], ['Carmela Clutch', 'Francesca Le', 'Evil Angel'])
            self.assertEqual(_text(root, 'series'), 'Evil Angel')
            for field in ('studio', 'maker', 'publisher', 'label'):
                self.assertEqual(_text(root, field), 'Gamma Enterprises', field)
            self.assertEqual(_text(root, 'year'), '2022')
            self.assertIn('Cute brunette Carmela Clutch', _text(root, 'plot'))
            # outline 只写首句概要，不与 plot 全文重复；不写源简介 originalplot。
            self.assertNotEqual(_text(root, 'outline'), _text(root, 'plot'))
            self.assertLessEqual(len(_text(root, 'outline')), 81)
            self.assertIsNone(_text(root, 'originalplot'))
            # duration 2302 秒 -> 38 分钟
            self.assertEqual(_text(root, 'runtime'), '38')
            self.assertEqual(_texts(root, 'poster'), ['poster.jpg', 'poster.jpg'])
            self.assertEqual(_texts(root, 'thumb'), ['thumb.jpg', 'thumb.jpg'])
            self.assertEqual(_texts(root, 'fanart'), ['fanart.jpg', 'fanart.jpg'])
            self.assertEqual(_text(root, 'background'), 'fanart.jpg')
            self.assertEqual(_text(root, 'trailer'), 'https://trailers-fame.gammacdn.com/6/7/6/5/c85676/trailers/85676_01/tr_85676_01_1080p.mp4')

            actors = root.getElementsByTagName('actor')
            self.assertEqual([_text(actor, 'name') for actor in actors], ['Carmela Clutch', 'Francesca Le'])  # 只留女性
            self.assertEqual([_text(actor, 'type') for actor in actors], ['Actor', 'Actor'])

            tags = _texts(root, 'tag')
            genres = _texts(root, 'genre')
            # tag 只写 TPDB 标签，genre 只写类型类，演员只进 actor/set，不整表双写。
            for expected in ('Anal', 'Threesome'):
                self.assertIn(expected, tags)
            for unexpected in ('Carmela Clutch', 'Mark Wood', '4K', '系列:Evil Angel'):
                self.assertNotIn(unexpected, tags)
            self.assertEqual(genres, ['系列:Evil Angel', '片商:Gamma Enterprises', '发行:Gamma Enterprises', '4K'])
            self.assertEqual(len(tags), len(set(tags)))

            self.assertEqual(_text(root, 'num'), 'Carmela Clutch: Fabulous Anal 3-Way! (2022)')
            self.assertEqual(_text(root, 'premiered'), '2022-01-03')
            self.assertEqual(_text(root, 'releasedate'), '2022-01-03')
            self.assertEqual(_text(root, 'release'), '2022-01-03')
            self.assertTrue(_text(root, 'cover').startswith(fake_tpdb.get_url()))
            self.assertIn('bg-evil-angel', _text(root, 'cover'))
            self.assertEqual(_text(root, 'website'), 'https://evilangel.com/en/video/Carmela-Clutch-Fabulous-Anal-3-Way/198543')
            self.assertEqual(_text(root, 'theporndbid'), 'scenes/1678283')
            self.assertEqual(_text(root, 'guid'), '77fae2fd-cf47-4232-ae04-1ffbc7886ba6')
            self.assertEqual(_text(root, 'theporndbguid'), '77fae2fd-cf47-4232-ae04-1ffbc7886ba6')
            # 空字段不写空标签
            self.assertNotIn('<outline/>', output)
            self.assertNotIn('<phash/>', output)
            self.assertNotIn('<dateadded/>', output)
            self.assertNotIn('<fileinfo/>', output)

    def test_writing_xml_metadata_genre_flag_off(self):
        """enable_metadataapi_genres 关闭时 genre 只写默认类型，tag 只写 TPDB 标签。"""
        with environment() as (_path, _fake_tpdb, config):
            config.enable_metadataapi_genres = False
            name = parse_file_name('EvilAngel.22.01.03.Carmela.Clutch.Fabulous.Anal.3-Way.XXX.mp4', config)
            results = match(name, config)
            output = write_movie_xml_file(results.results[0].looked_up, config)
            root = parseString(output.encode('UTF-8'))
            self.assertEqual(_texts(root, 'genre'), ['Adult'])
            self.assertIn('Anal', _texts(root, 'tag'))
            self.assertNotIn('系列:Evil Angel', _texts(root, 'tag'))

    def test_writing_xml_metadata_translated_and_empty_trailer(self):
        """译后标题/简介进 title/plot，只保留译文不写 originalplot；短简介省略 outline；trailer 可为空标签。"""
        config = utils.sample_config()
        config.translate_mode = 'none'
        info = LookedUpFileInfo()
        info.site = 'DorcelClub'
        info.date = '2023-07-24'
        info.name = '中文标题'
        info.original_name = 'Original Title'
        info.description = '中文简介'
        info.original_description = 'English plot'
        info.duration = 38
        info.resolution = 1080
        info.performers = [Performer('Jane Doe', 'Female'), Performer('John Doe', 'Male'), Performer('Alex Doe', None)]
        info.tags = ['Drama']
        output = write_movie_xml_file(info, config)
        root = parseString(output.encode('UTF-8'))
        self.assertEqual(_text(root, 'title'), 'Original Title (2023)')
        self.assertEqual(_text(root, 'num'), 'Original Title (2023)')
        self.assertEqual(_text(root, 'originaltitle'), 'Original Title')
        self.assertEqual(_text(root, 'sorttitle'), 'Original Title')
        self.assertEqual(_text(root, 'plot'), '中文简介')
        self.assertIsNone(_text(root, 'outline'))
        self.assertIsNone(_text(root, 'originalplot'))
        # duration 38 已是分钟，不再换算
        self.assertEqual(_text(root, 'runtime'), '38')
        self.assertEqual(_texts(root, 'tag'), ['Drama'])
        self.assertIn('1080p', _texts(root, 'genre'))
        self.assertIn('<trailer/>', output)
        # actor/set 只留女性：男性过滤，性别判定不了的保留。
        self.assertEqual([_text(actor, 'name') for actor in root.getElementsByTagName('actor')], ['Jane Doe', 'Alex Doe'])
        self.assertEqual([s.getElementsByTagName('name')[0].firstChild.data for s in root.getElementsByTagName('set')], ['Jane Doe', 'Alex Doe', 'DorcelClub'])
        # 无图片/来源时不写空标签
        self.assertNotIn('<poster', output)
        self.assertNotIn('<cover', output)
        self.assertNotIn('<website', output)


if __name__ == '__main__':
    unittest.main()
