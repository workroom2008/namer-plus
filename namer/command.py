"""
Tools for working with files and directories in namer.
"""

import argparse
import gzip
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from platform import system
from typing import Iterable, List, Optional, Sequence, Tuple

import jsonpickle
from loguru import logger

from namer.comparison_results import ComparisonResults, LookedUpFileInfo, SceneType
from namer.configuration import NamerConfig
from namer.configuration_utils import default_config
from namer.ffmpeg import FFProbeResults
from namer.fileinfo import FileInfo, parse_file_name


# noinspection PyDataclass
@dataclass(init=False, repr=False, eq=True, order=False, unsafe_hash=True, frozen=False)
class Command:
    input_file: Path
    """
    This is the original user/machine input of a target path.
    If this path is a directory a movie is found within it (recursively).
    If this file is a the movie file itself, the parent directory is calculated.
    """
    target_movie_file: Path
    """
    The movie file this name is targeting.
    """
    target_directory: Optional[Path] = None
    """
    The containing directory of a File.  This may be the immediate parent directory, or higher up, depending
    on whether a directory was selected as the input to a naming process.
    """
    parsed_dir_name: bool
    """
    Was the input file a directory and is parsing directory names configured?
    """
    parsed_file: Optional[FileInfo] = None
    """
    The parsed file name.
    """

    inplace: bool = False
    """
    Was the command told to keep the files in place.
    """

    write_from_nfos: bool = False
    """
    Should .nfo files be used as a source of metadata and writen into file tag info and used for naming.
    """

    tpdb_id: Optional[str] = None
    """
    The _id used to identify video in tpdb
    """

    is_auto: bool = True
    """
    If False then it means command was from web ui
    """

    config: NamerConfig

    def get_command_target(self):
        return str(self.target_movie_file.resolve())


class DuplicateFileError(Exception):
    """目标位置已有同名/同编号文件，重复跳过：不覆盖、不删除，由调用方把源文件移到失败目录。"""

    def __init__(self, source: Path, existing: Path):
        self.source = source
        self.existing = existing
        super().__init__(f'重复文件跳过：目标已存在 {existing}，源文件 {source} 不覆盖、不删除')


def _subtitle_extensions(config: NamerConfig) -> List[str]:
    extensions = getattr(config, 'subtitle_extensions', None) or ['srt', 'ass', 'ssa', 'vtt', 'sub']
    return [str(ext).lower().lstrip('.') for ext in extensions]


def find_subtitle_files(video_file: Path, config: NamerConfig, extra_dirs: Optional[Sequence[Path]] = None) -> List[Tuple[Path, str]]:
    """
    找与视频同 stem 的字幕，含 .chs/.cht/.eng 等中缀。
    返回 (字幕路径, 中缀) 列表，中缀形如 '.chs'，无中缀时为 ''；扩展名大小写原样保留在文件名里。
    extra_dirs 用于目录输入时也在输入目录（及子目录）里找字幕。
    """
    if not getattr(config, 'subtitle_follow', True):
        return []
    extensions = _subtitle_extensions(config)
    stem = video_file.stem
    candidates: List[Path] = []
    seen = set()

    search_dirs = [video_file.parent]
    for extra in extra_dirs or []:
        if extra and extra not in search_dirs:
            search_dirs.append(extra)

    for directory in search_dirs:
        if not directory or not directory.is_dir():
            continue
        # 视频所在目录只看同层；额外目录（目录输入）递归找，避免漏掉根目录/子目录里的字幕。
        paths = directory.iterdir() if directory == video_file.parent else directory.rglob('*')
        for path in paths:
            if not path.is_file():
                continue
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            candidates.append(path)

    subtitles: List[Tuple[Path, str]] = []
    for path in sorted(candidates):
        name = path.name
        if not name.startswith(stem + '.'):
            continue
        remainder = name[len(stem) + 1 :]
        parts = remainder.split('.')
        if len(parts) < 1 or parts[-1].lower() not in extensions:
            continue
        infix_parts = parts[:-1]
        if any(not part for part in infix_parts):
            continue
        infix = ('.' + '.'.join(infix_parts)) if infix_parts else ''
        subtitles.append((path, infix))
    return subtitles


def _same_file(one: Path, other: Path) -> bool:
    try:
        return one.exists() and other.exists() and one.samefile(other)
    except OSError:
        return False


def _non_conflicting_path(target: Path) -> Path:
    """目标已存在时在扩展名前加 (1)/(2)…，不覆盖已有文件。"""
    if not target.exists():
        return target
    infix = 1
    while True:
        candidate = target.with_name(f'{target.stem}({infix}){target.suffix}')
        if not candidate.exists():
            return candidate
        infix += 1


def move_command_files(target: Optional[Command], new_target: Path, is_auto: bool = True) -> Optional[Command]:
    if not target:
        return None

    Path(new_target).mkdir(parents=True, exist_ok=True)
    if target.target_directory and target.input_file == target.target_directory:
        working_dir = Path(new_target) / target.target_directory.name
        if _same_file(target.target_directory, working_dir):
            output = make_command(working_dir, target.config, is_auto=is_auto)
        else:
            working_dir = _non_conflicting_path(working_dir)
            logger.info('移动目录 {} 到 {} 处理', target.target_directory, working_dir)
            shutil.move(target.target_directory, working_dir)
            output = make_command(working_dir, target.config, is_auto=is_auto)
    else:
        working_file = Path(new_target) / target.target_movie_file.name
        if _same_file(target.target_movie_file, working_file):
            output = make_command(working_file, target.config, is_auto=is_auto)
        else:
            # 字幕跟随：watch -> work -> failed 各阶段同名字幕一起走，免得留在原地成孤儿。
            subtitles = find_subtitle_files(target.target_movie_file, target.config)
            working_file = _non_conflicting_path(working_file)
            shutil.move(target.target_movie_file, working_file)
            logger.info('移动文件 {} 到 {} 处理', target.target_movie_file, working_file)
            for subtitle, infix in subtitles:
                subtitle_target = _non_conflicting_path(Path(new_target) / (working_file.stem + infix + subtitle.suffix))
                shutil.move(subtitle, subtitle_target)
                logger.info('字幕跟随移动 {} 到 {}', subtitle, subtitle_target)
            output = make_command(working_file, target.config, is_auto=is_auto)

    if output:
        output.tpdb_id = target.tpdb_id
        output.inplace = target.inplace
        output.write_from_nfos = target.write_from_nfos

    return output


def write_log_file(movie_file: Optional[Path], match_attempts: Optional[ComparisonResults], namer_config: NamerConfig) -> Optional[Path]:
    """
    Given porndb scene results sorted by how closely they match a file,  write the contents
    of the result matches to a log file with json pickle, the ui could reconstitute the results
    """
    log_name = None
    if movie_file:
        log_name = movie_file.with_name(movie_file.stem + '_namer.json.gz')
        logger.info('写入日志到 {}', log_name)
        with open(log_name, 'wb') as log_file:
            if match_attempts:
                for result in match_attempts.results:
                    del result.looked_up.original_query
                    del result.looked_up.original_response

            json_out = jsonpickle.encode(match_attempts, separators=(',', ':'), keys=False)
            if json_out:
                json_out = json_out.encode('UTF-8')
                json_out = gzip.compress(json_out)
                log_file.write(json_out)

        set_permissions(log_name, namer_config)

    return log_name


def _set_perms(target: Path, config: NamerConfig):
    file_perm: Optional[int] = int(str(config.set_file_permissions), 8) if config.set_file_permissions else None
    dir_perm: Optional[int] = int(str(config.set_dir_permissions), 8) if config.set_dir_permissions else None

    if config.set_gid or config.set_uid:
        os.lchown(target, uid=config.set_uid if config.set_uid else -1, gid=config.set_gid if config.set_gid else -1)

    if target.is_dir() and dir_perm:
        target.chmod(dir_perm)
    elif target.is_file() and file_perm:
        target.chmod(file_perm)


def set_permissions(file: Optional[Path], config: NamerConfig):
    """
    Given a file or dir, set permissions from NamerConfig.set_file_permissions,
    NamerConfig.set_dir_permissions, and uid/gid if set for the current process recursively.
    """
    if system() != 'Windows' and file and file.exists() and config.update_permissions_ownership:
        _set_perms(file, config)
        if file.is_dir():
            for target in file.rglob('**/*'):
                _set_perms(target, config)


def extract_relevant_attributes(ffprobe_results: Optional[FFProbeResults], config: NamerConfig) -> Tuple[float, int, int]:
    if not ffprobe_results:
        return 0, 0, 0

    stream = ffprobe_results.get_default_video_stream()
    if not stream:
        return 0, 0, 0

    return stream.duration, stream.height if stream.height else 0, get_codec_value(stream.codec_name.lower(), config)


def get_codec_value(codec: str, config: NamerConfig) -> int:
    desired_codecs = list(config.desired_codec)
    desired_codecs.reverse()
    if codec in desired_codecs:
        return desired_codecs.index(codec) + 1

    return 0


def greater_than(seq1: Sequence, seq2: Sequence) -> bool:
    for val in zip(seq1, seq2):
        if val[0] > val[1]:
            return True

        if val[0] == val[1]:
            continue
        else:
            return False

    return False  # equal


def selected_best_movie(movies: List[str], config: NamerConfig) -> Optional[Path]:
    # This could use a lot of work.
    if movies:
        selected = Path(movies[0])
        selected_values = extract_relevant_attributes(config.ffmpeg.ffprobe(selected), config)
        for current_movie_str in movies:
            current_movie = Path(current_movie_str)
            current_values = extract_relevant_attributes(config.ffmpeg.ffprobe(current_movie), config)
            if current_values[1] <= config.max_desired_resolutions or config.max_desired_resolutions == -1:  # noqa: SIM102
                if greater_than(current_values, selected_values):
                    selected_values = current_values
                    selected = current_movie

        return selected

    return None


def move_to_final_location(command: Command, new_metadata: LookedUpFileInfo) -> Command:
    """
    把视频（及同名字幕）移到最终位置。
    duplicate_policy=skip（默认）时，目标已存在且不是同一文件、或同目录同 stem 已有其它视频，
    抛 DuplicateFileError，不覆盖不删除，由 process_file 把源文件移到失败目录。
    duplicate_policy 非 skip 时走旧逻辑：加 (1)/(2) 后缀避让，preserve_duplicates=False 时只留最佳一份。
    """
    name_template = get_inplace_name_template_by_type(command.config, new_metadata.type)

    target_dir = command.target_movie_file.parent
    if command.target_directory:
        name_template = get_new_relative_path_name_template_by_type(command.config, new_metadata.type)
        target_dir = command.target_directory.parent

    if not command.inplace:
        name_template = get_new_relative_path_name_template_by_type(command.config, new_metadata.type)
        target_dir = command.config.dest_dir

    duplicate_skip = str(getattr(command.config, 'duplicate_policy', 'skip') or 'skip').lower() == 'skip'
    source_movie = command.target_movie_file
    extra_dirs = [command.target_directory] if command.target_directory else []
    subtitles = find_subtitle_files(source_movie, command.config, extra_dirs=extra_dirs)

    movies: List[str] = []
    if duplicate_skip:
        relative_path = Path(new_metadata.new_file_name(name_template, command.config, '(0)'))
        movie_name = (target_dir / relative_path).resolve()
        if movie_name.exists() and not _same_file(source_movie, movie_name):
            raise DuplicateFileError(source_movie, movie_name)
        # 同目录同 stem 已有其它视频（如同编号的 .mkv）也算重复。
        if movie_name.parent.is_dir():
            target_extensions = [str(ext).lower().lstrip('.') for ext in command.config.target_extensions]
            for existing in sorted(movie_name.parent.iterdir()):
                if existing.is_file() and existing.stem == movie_name.stem and existing.suffix.lower().lstrip('.') in target_extensions and not _same_file(source_movie, existing):
                    raise DuplicateFileError(source_movie, existing)
        # 字幕目标已存在同样跳过，避免覆盖已有字幕；先全部检查再移动任何文件。
        for subtitle, infix in subtitles:
            subtitle_target = movie_name.parent / (movie_name.stem + infix + subtitle.suffix)
            if subtitle_target.exists() and not _same_file(subtitle, subtitle_target):
                raise DuplicateFileError(subtitle, subtitle_target)
    else:
        infix = 0
        while True:
            relative_path = Path(new_metadata.new_file_name(name_template, command.config, f'({infix})'))
            movie_name = (target_dir / relative_path).resolve()
            infix += 1
            if not movie_name.exists():
                break

            movies.append(str(movie_name))
            if _same_file(source_movie, movie_name):
                break

    movie_name.parent.mkdir(exist_ok=True, parents=True)
    if not _same_file(source_movie, movie_name):
        shutil.move(source_movie, movie_name)
        logger.info('视频已移动到最终位置 {}', movie_name)
    movies.append(str(movie_name))

    # 字幕跟随：改成与视频同名，保留 .chs/.eng 等中缀与原扩展名。
    for subtitle, infix in subtitles:
        if not subtitle.exists():
            continue
        subtitle_target = movie_name.parent / (movie_name.stem + infix + subtitle.suffix)
        if _same_file(subtitle, subtitle_target):
            continue
        if not duplicate_skip:
            subtitle_target = _non_conflicting_path(subtitle_target)
        shutil.move(subtitle, subtitle_target)
        logger.info('字幕跟随移动 {} 到 {}', subtitle, subtitle_target)

    # preserve_duplicates 旧逻辑仅在 duplicate_policy 非 skip 时走。
    if not duplicate_skip and not command.config.preserve_duplicates and movies:
        relative_path = Path(new_metadata.new_file_name(name_template, command.config, '(0)'))
        final_location = (target_dir / relative_path).resolve()
        selected_movie = selected_best_movie(movies, command.config)
        if selected_movie:
            movies.remove(str(selected_movie))
            if str(selected_movie.resolve()) != str(final_location.resolve()):
                movies.remove(str(final_location))
                final_location.unlink()
                shutil.move(selected_movie, final_location)
                movie_name = final_location

            for movie in movies:
                Path(movie).unlink()

    containing_dir: Optional[Path] = None
    if relative_path.parts:
        containing_dir = target_dir / relative_path.parent

    # 目录输入时保留其它文件（字幕已在上面跟随改名，这里跳过已处理字幕的残留检查）。
    if command.target_directory and command.target_directory.exists() and not command.config.del_other_files and containing_dir:
        containing_dir.mkdir(parents=True, exist_ok=True)
        logger.info('移动目录内其它文件到 {}，来源 {}', containing_dir, command.target_directory)
        possible_log = source_movie.parent / (source_movie.stem + '_namer.json.gz')
        if possible_log.exists():
            possible_log.unlink()

        for file in list(command.target_directory.iterdir()):
            if _same_file(file, movie_name):
                continue
            dest_file = containing_dir / file.name
            if _same_file(file, dest_file):
                continue
            dest_file = _non_conflicting_path(dest_file) if dest_file.exists() else dest_file
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(file, dest_file)

    if command.target_directory and containing_dir:
        set_permissions(containing_dir, command.config)
    else:
        set_permissions(movie_name, command.config)

    output = Command()
    output.target_movie_file = movie_name
    output.input_file = movie_name

    if containing_dir:
        output.target_directory = containing_dir
        output.input_file = containing_dir

    if command.target_directory and command.target_directory.exists() and not is_relative_to(output.target_directory, command.target_directory):
        shutil.rmtree(command.target_directory)

    return output


def is_relative_to(potential_sub: Optional[Path], potential_parent: Optional[Path]) -> bool:
    try:
        if potential_sub and potential_parent:
            potential_sub.resolve().relative_to(potential_parent.resolve())
            return True
        return False
    except ValueError:
        return False


def is_interesting_movie(path: Optional[Path], config: NamerConfig) -> bool:
    if not path:
        return False

    exists = path.exists()
    suffix = path.suffix.lower()[1:] in config.target_extensions
    size = path.stat().st_size / (1024 * 1024) >= config.min_file_size if path.is_file() else False

    return exists and size and suffix


def gather_target_files_from_dir(dir_to_scan: Path, config: NamerConfig) -> Iterable[Command]:
    """
    Find files to process in a target directory.
    """
    if dir_to_scan and dir_to_scan.is_dir() and dir_to_scan.exists():
        logger.info('扫描目录 {} 查找待处理子目录/文件', dir_to_scan)
        mapped: Iterable = map(lambda file: make_command((dir_to_scan / file), config), dir_to_scan.iterdir())
        filtered: Iterable[Command] = filter(lambda file: file is not None, mapped)  # type: ignore
        return filtered

    return []


def __exact_command(target_movie_file: Path, target_dir: Optional[Path], config: NamerConfig) -> Command:
    """
    Given a target movie file and a target containing directory, parse appropriate names as determined by
    config, aka, "prefer_dir_name_if_available".
    """
    command = Command()
    command.target_directory = target_dir
    command.target_movie_file = target_movie_file
    command.parsed_dir_name = bool(target_dir and config.prefer_dir_name_if_available)
    command.config = config
    name = target_movie_file.name

    parsed_dir_name = False
    if target_dir and config.prefer_dir_name_if_available:
        name = target_dir.name + target_movie_file.suffix
        parsed_dir_name = True

    command.parsed_file = parse_file_name(name, config)
    command.parsed_dir_name = parsed_dir_name

    return command


def find_target_file(root_dir: Path, config: NamerConfig) -> Optional[Path]:
    """
    returns largest matching file
    """
    list_of_files = list(root_dir.rglob('**/*.*'))
    file = None
    if list_of_files:
        for target_ext in config.target_extensions:
            filtered = list(filter(lambda o, ext=target_ext: o.suffix and o.suffix.lower()[1:] == ext, list_of_files))
            if not file and filtered:
                file = max(filtered, key=lambda x: x.stat().st_size)

    return file


def make_command(input_file: Path, config: NamerConfig, nfo: bool = False, inplace: bool = False, uuid: Optional[str] = None, ignore_file_restrictions: bool = False, is_auto: bool = True) -> Optional[Command]:
    """
    after finding target directory and target movie from input, returns file name descriptors.
    """
    target_dir = input_file if input_file.is_dir() else None
    target_movie = input_file if not input_file.is_dir() else find_target_file(input_file, config)
    if not target_movie:
        return None

    target_file = __exact_command(target_movie, target_dir, config)
    target_file.input_file = input_file
    target_file.tpdb_id = uuid
    target_file.write_from_nfos = nfo
    target_file.inplace = inplace
    target_file.is_auto = is_auto

    output = target_file if is_interesting_movie(target_file.target_movie_file, config) or ignore_file_restrictions else None

    return output


def make_command_relative_to(input_dir: Path, relative_to: Path, config: NamerConfig, nfo: bool = False, inplace: bool = False, uuid: Optional[str] = None, is_auto: bool = True) -> Optional[Command]:
    """
    Ensure we are going to handle the directory relative to another directory, rather than just the file
    specified
    """
    if is_relative_to(input_dir, relative_to):
        relative_path = input_dir.resolve().relative_to(relative_to.resolve())
        if relative_path:
            target_file = relative_to / relative_path.parts[0]
            return make_command(target_file, config, nfo, inplace, uuid, is_auto=is_auto)

    return None


def get_inplace_name_template_by_type(config: NamerConfig, scene_type: Optional[SceneType] = None):
    name_template = None
    if scene_type:
        if scene_type == SceneType.SCENE:
            name_template = config.inplace_name_scene
        elif scene_type == SceneType.MOVIE:
            name_template = config.inplace_name_movie
        elif scene_type == SceneType.JAV:
            name_template = config.inplace_name_jav

    if not name_template:
        name_template = config.inplace_name

    return name_template


def get_new_relative_path_name_template_by_type(config: NamerConfig, scene_type: Optional[SceneType] = None):
    name_template = None
    if scene_type:
        if scene_type == SceneType.SCENE:
            name_template = config.new_relative_path_name_scene
        elif scene_type == SceneType.MOVIE:
            name_template = config.new_relative_path_name_movie
        elif scene_type == SceneType.JAV:
            name_template = config.new_relative_path_name_jav

    if not name_template:
        name_template = config.new_relative_path_name

    return name_template


def main(arg_list: List[str]):
    """
    Attempt to parse a name.
    """
    description = 'You are using the file name parser of the Namer project. Expects a single input, and will output the contents of FileInfo, which is the internal input to the namer_metadatapi.py script. Output will be the representation of that FileInfo.\n'
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('-f', '--file', help='String to parse for name parts', required=True)
    parser.add_argument('-c', '--configfile', help='override location for a configuration file.', type=Path)
    args = parser.parse_args(arg_list)
    target = Path(args.file).resolve()
    config_file = Path(args.configfile).resolve()
    target_file = make_command(target, default_config(config_file))
    if target_file:
        print(target_file.parsed_file)


if __name__ == '__main__':
    main(arg_list=sys.argv[1:])
