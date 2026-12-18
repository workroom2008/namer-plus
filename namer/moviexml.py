"""
Reads movie.xml (your.movie.name.nfo) of Emby/Jellyfin format in to a LookedUpFileInfo,
allowing the metadata to be written in to video files (currently only mp4's),
or used in renaming the video file.

写入的 nfo 对齐 mdcng 产出样例（如 DorcelClub.23.07.24）：title/num 为「标题 (年份)」与文件名同名，
originaltitle/sorttitle 为原标题，plot 只保留翻译后的简介全文（不写源简介 originalplot），outline 只写首句概要（与 plot 相同时省略），
poster/thumb/fanart 指向同目录固定名图片；演员只进 actor/set 且只留女性（男性过滤、性别未知保留），tag 只写 TPDB 标签，genre 只写系列/片商/发行/分辨率，不再整表双写。
"""

import re
from pathlib import Path
from typing import Any, List, Optional
from xml.dom.minidom import Document, Element, parseString

from namer.command import set_permissions
from namer.comparison_results import LookedUpFileInfo, Performer
from namer.configuration import NamerConfig
from namer.videophash import PerceptualHash


def get_childnode(node: Element, name: str) -> Optional[Element]:
    nodes = node.getElementsByTagName(name)
    return nodes[0] if nodes else None


def get_all_childnode(node: Element, name: str) -> List[Element]:
    return node.getElementsByTagName(name)


def get_childnode_text(node: Element, name: str) -> Optional[str]:
    nodes = node.getElementsByTagName(name)
    if nodes and nodes[0].childNodes:
        return nodes[0].childNodes[0].data
    return None


def get_all_childnode_text(node: Element, name: str) -> List[str]:
    return [x.childNodes[0].data for x in node.getElementsByTagName(name) if x.childNodes]


def parse_movie_xml_file(xml_file: Path) -> LookedUpFileInfo:
    """
    Parse an Emby/Jellyfin xml file and creates a LookedUpFileInfo from the data.
    """
    content = xml_file.read_text(encoding='UTF-8')

    movie: Any = parseString(bytes(content, encoding='UTF-8'))
    info = LookedUpFileInfo()
    # mdcng 式 nfo 的 title 带编号前缀且可能是译文，优先取 originaltitle 作为原标题。
    info.original_name = get_childnode_text(movie, 'originaltitle') or get_childnode_text(movie, 'title')
    info.name = info.original_name
    # series 是站点；studio 已是片商（parent/network），没有 series 时退回 studio。
    info.site = get_childnode_text(movie, 'series') or (get_all_childnode_text(movie, 'studio') or [None])[0]
    maker = get_childnode_text(movie, 'maker') or (get_all_childnode_text(movie, 'studio') or [None])[0]
    if maker and maker != info.site:
        info.parent = maker
    info.date = get_childnode_text(movie, 'premiered') or get_childnode_text(movie, 'releasedate') or get_childnode_text(movie, 'release')
    info.description = get_childnode_text(movie, 'plot') or get_childnode_text(movie, 'outline')
    info.original_description = get_childnode_text(movie, 'originalplot') or info.description
    info.source_url = get_childnode_text(movie, 'website') or get_childnode_text(movie, 'sourceid')
    info.trailer_url = get_childnode_text(movie, 'trailer')
    runtime = get_childnode_text(movie, 'runtime')
    if runtime and str(runtime).strip().isdigit():
        info.duration = int(str(runtime).strip())

    art = get_childnode(movie, 'art')
    if art is not None:
        info.poster_url = get_childnode_text(art, 'poster')
        info.background_url = get_childnode_text(art, 'background') or get_childnode_text(art, 'fanart')
    if not info.poster_url:
        poster = get_childnode_text(movie, 'poster')
        # poster.jpg 这类固定名只在同目录真实存在时才有意义，相对 nfo 目录解析。
        if poster and (xml_file.parent / poster).exists():
            info.poster_url = poster
    if not info.background_url:
        fanart = get_childnode_text(movie, 'fanart')
        if fanart and (xml_file.parent / fanart).exists():
            info.background_url = fanart

    info.performers = []
    for actor in get_all_childnode(movie, 'actor'):
        name = get_childnode_text(actor, 'name')
        if actor and name:
            performer = Performer(name)
            performer.alias = get_childnode_text(actor, 'alias')
            performer.role = get_childnode_text(actor, 'role')
            performer.image = get_childnode_text(actor, 'image')
            info.performers.append(performer)

    phoenixadulturlid = get_childnode_text(movie, 'phoenixadulturlid')
    if phoenixadulturlid:
        info.look_up_site_id = phoenixadulturlid
        if not info.source_url:
            info.source_url = phoenixadulturlid

    theporndbid = get_childnode_text(movie, 'theporndbid')
    if theporndbid:
        info.uuid = theporndbid
    info.guid = get_childnode_text(movie, 'guid') or get_childnode_text(movie, 'theporndbguid')

    performer_names = {performer.name for performer in info.performers}
    info.tags = []
    for genre in get_all_childnode_text(movie, 'genre'):
        genre = str(genre).strip()
        # 双写进 genre 的演员名、分辨率与系列/片商/发行前缀不是原始标签，读回时剔除。
        if not genre or genre in performer_names or genre.startswith(('系列:', '片商:', '发行:')) or re.fullmatch(r'(\d+K|\d+p)', genre):
            continue
        if genre not in info.tags:
            info.tags.append(genre)

    info.original_parsed_filename = None
    info.original_query = None
    info.original_response = None

    return info


def add_sub_element(doc: Document, parent: Element, name: str, text: Optional[str] = None, always: bool = False) -> Optional[Element]:
    """添加子元素；空文本默认不写空标签（trailer 等需要保留空标签时传 always=True）。"""
    if not text and not always:
        return None
    sub_element = doc.createElement(name)
    parent.appendChild(sub_element)

    if text:
        txt_node = doc.createTextNode(str(text))
        sub_element.appendChild(txt_node)

    return sub_element


def add_all_sub_element(doc: Document, parent: Element, name: str, text_list: List[str]) -> None:
    if text_list:
        for text in text_list:
            if text:
                add_sub_element(doc, parent, name, text)


def _is_male_performer(performer: Performer) -> bool:
    """role 存 TPDB gender（Female/Male）。只过滤明确男性；判定不了（空/未知）保留。"""
    role = str(performer.role or '').strip().lower()
    if not role or 'female' in role:
        return False
    return role in ('male', 'man', 'm') or 'male' in role


def _resolution_label(resolution: Optional[int]) -> Optional[str]:
    if not resolution:
        return None
    if resolution >= 4320:
        return '8K'
    if resolution >= 2160:
        return '4K'
    if resolution >= 1440:
        return '1440p'
    if resolution >= 1080:
        return '1080p'
    if resolution >= 720:
        return '720p'
    if resolution >= 480:
        return '480p'
    return f'{resolution}p'


def _runtime_minutes(duration: Optional[int]) -> Optional[str]:
    """duration 大于 600 视为秒换算成分钟，否则视为已是分钟。"""
    if not duration:
        return None
    minutes = int(round(duration / 60)) if duration > 600 else int(duration)
    return str(minutes) if minutes > 0 else None


def _outline_summary(description: Optional[str]) -> Optional[str]:
    """outline 只写简短概要：取首句、上限约 80 字；与 plot 全文相同时省略，避免重复。"""
    if not description:
        return None
    text = ' '.join(str(description).split())
    if len(text) <= 80:
        return None
    matched = re.match(r'^(.{10,}?[。！？.!?])', text)
    summary = matched.group(1).strip() if matched else text[:80].rstrip() + '…'
    if len(summary) > 80:
        summary = summary[:80].rstrip() + '…'
    return summary if summary and summary != text else None


def write_movie_xml_file(info: LookedUpFileInfo, config: NamerConfig, trailer: Optional[Path] = None, poster: Optional[Path] = None, background: Optional[Path] = None, phash: Optional[PerceptualHash] = None) -> str:
    """
    Parse porndb info and create an Emby/Jellyfin xml file from the data.
    字段对齐 mdcng 样例；空字段不写空标签（trailer 除外，可为空标签）。
    """
    doc = Document()
    root: Element = doc.createElement('movie')
    doc.appendChild(root)

    number = info.title_year or info.number
    original_title = info.original_name or info.name
    # title/num = 「标题 (年份)」，与文件夹/文件同名；originaltitle/sorttitle 用原标题。
    title = number
    add_sub_element(doc, root, 'title', title)
    add_sub_element(doc, root, 'originaltitle', original_title)
    add_sub_element(doc, root, 'sorttitle', original_title)
    add_sub_element(doc, root, 'tagline', f'发行日期: {info.date}' if info.date else None)
    add_sub_element(doc, root, 'customrating', 'NC-17')
    add_sub_element(doc, root, 'mpaa', 'NC-17')

    # nfo actor/set 只留女性演员（用户定）：男性全部过滤，性别判定不了的保留。
    visible_performers = [performer for performer in info.performers if performer.name and not _is_male_performer(performer)]
    performer_names = [
        f'{performer.name} ({performer.disambiguation})' if config.use_disambiguation and performer.disambiguation else performer.name
        for performer in visible_performers
    ]
    # set = 每位演员与站点各一个合集（对齐 mdcng 样例），series = 站点。
    for set_name in performer_names + ([info.site] if info.site else []):
        set_element = doc.createElement('set')
        root.appendChild(set_element)
        add_sub_element(doc, set_element, 'name', set_name)
    add_sub_element(doc, root, 'series', info.site)

    maker = info.parent or info.network or info.site
    add_sub_element(doc, root, 'studio', maker)
    add_sub_element(doc, root, 'maker', maker)
    add_sub_element(doc, root, 'publisher', maker)
    add_sub_element(doc, root, 'label', maker)

    add_sub_element(doc, root, 'year', info.date[:4] if info.date else None)
    # plot 只保留译后简介全文，不写源简介；outline = 首句概要（与 plot 相同时省略）。
    add_sub_element(doc, root, 'outline', _outline_summary(info.description))
    add_sub_element(doc, root, 'plot', info.description)
    add_sub_element(doc, root, 'runtime', _runtime_minutes(info.duration))

    # 图片指向同目录固定名；未下载（enabled_poster 关）时保留远程 URL 以免指向不存在的文件。
    poster_ref = poster.name if poster else ('poster.jpg' if config.enabled_poster and info.poster_url else info.poster_url)
    fanart_ref = background.name if background else ('fanart.jpg' if config.enabled_poster and info.background_url else info.background_url)
    thumb_source = info.background_url or info.poster_url
    thumb_ref = 'thumb.jpg' if config.enabled_poster and (background or poster or thumb_source) else thumb_source
    add_sub_element(doc, root, 'poster', poster_ref)
    add_sub_element(doc, root, 'thumb', thumb_ref)
    add_sub_element(doc, root, 'fanart', fanart_ref)
    add_sub_element(doc, root, 'trailer', str(trailer) if trailer else info.trailer_url, always=True)

    for performer in visible_performers:
        actor = doc.createElement('actor')
        root.appendChild(actor)
        add_sub_element(doc, actor, 'name', f'{performer.name} ({performer.disambiguation})' if config.use_disambiguation and performer.disambiguation else performer.name)
        add_sub_element(doc, actor, 'type', 'Actor')
        add_sub_element(doc, actor, 'alias', performer.alias)
        add_sub_element(doc, actor, 'role', performer.role)
        # 演员图默认不下载，nfo 只引用已下载到本地的演员图，不写远程 URL。
        if isinstance(performer.image, Path):
            add_sub_element(doc, actor, 'image', performer.image.name)
            add_sub_element(doc, actor, 'thumb', performer.image.name)

    # 重复收敛（与 mdcng 的差异）：演员只进 actor/set；tag 只写 TPDB 原始标签；
    # genre 只写类型类（系列/片商/发行/分辨率），不再 tag 与 genre 整表双写。
    tag_list: List[str] = []
    for candidate in info.tags:
        candidate = str(candidate).strip() if candidate else ''
        if candidate and candidate not in tag_list:
            tag_list.append(candidate)
    add_all_sub_element(doc, root, 'tag', tag_list)

    if config.enable_metadataapi_genres:
        genre_list: List[str] = []
        if info.site:
            genre_list.append(f'系列:{info.site}')
        if maker:
            genre_list.append(f'片商:{maker}')
            genre_list.append(f'发行:{maker}')
        resolution_label = _resolution_label(info.resolution)
        if resolution_label:
            genre_list.append(resolution_label)
        add_all_sub_element(doc, root, 'genre', genre_list)
    else:
        add_sub_element(doc, root, 'genre', config.default_genre)

    add_sub_element(doc, root, 'num', number)
    add_sub_element(doc, root, 'premiered', info.date)
    add_sub_element(doc, root, 'releasedate', info.date)
    add_sub_element(doc, root, 'release', info.date)
    add_sub_element(doc, root, 'cover', info.background_url or info.poster_url)
    add_sub_element(doc, root, 'website', info.source_url)
    add_sub_element(doc, root, 'theporndbid', str(info.uuid) if info.uuid else None)
    add_sub_element(doc, root, 'guid', str(info.guid) if info.guid else None)
    add_sub_element(doc, root, 'theporndbguid', str(info.guid) if info.guid else None)
    add_sub_element(doc, root, 'phash', str(phash.phash) if phash else None)
    add_sub_element(doc, root, 'sourceid', info.source_url)

    if poster_ref or fanart_ref or thumb_ref:
        art = doc.createElement('art')
        root.appendChild(art)
        add_sub_element(doc, art, 'poster', poster_ref)
        add_sub_element(doc, art, 'background', fanart_ref)
        add_sub_element(doc, art, 'fanart', fanart_ref)
        add_sub_element(doc, art, 'thumb', thumb_ref)

    return str(doc.toprettyxml(indent='  ', newl='\n', encoding='UTF-8'), encoding='UTF-8')


def write_nfo(video_file: Path, new_metadata: LookedUpFileInfo, namer_config: NamerConfig, trailer: Optional[Path], poster: Optional[Path], background: Optional[Path], phash: Optional[PerceptualHash]):
    """
    Writes an .nfo to the correct place for a video file.
    """
    if video_file and new_metadata and namer_config.write_nfo:
        target = video_file.parent / (video_file.stem + '.nfo')
        with open(target, 'wt', encoding='UTF-8') as nfo_file:
            data = write_movie_xml_file(new_metadata, namer_config, trailer, poster, background, phash)
            nfo_file.write(data)

        set_permissions(target, namer_config)
