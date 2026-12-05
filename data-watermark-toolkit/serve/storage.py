"""Project-relative paths for live experiment and dataset storage."""
from pathlib import Path
import re


_MAX_SUBDIRS = 6
_SUBDIR = re.compile(r"[\w-][\w .-]{0,63}\Z")


def _valid_subdir(name: str) -> bool:
    return bool(_SUBDIR.fullmatch(name)) and not name.endswith((" ", "."))


def target_directory(project: Path, root: Path, value, *, is_record) -> Path:
    """Accept the managed default or a directory below it, never symlink aliases."""
    default = root.relative_to(project)
    if value is None or value == "":
        value = default.as_posix()
    if not isinstance(value, str) or len(value) > 512:
        raise ValueError("目标路径必须是项目内的相对目录")
    parts = value.split("/")
    prefix = list(default.parts)
    nested = parts[len(prefix):]
    if parts[:len(prefix)] != prefix or len(nested) > _MAX_SUBDIRS or not all(map(_valid_subdir, nested)):
        raise ValueError(f"目标路径须为 {default.as_posix()} 或其子目录")
    directory = project
    for index, part in enumerate(parts):
        directory = directory / part
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError("目标路径必须是实际目录，不能使用符号链接")
        if index >= len(prefix) and is_record(directory):
            raise ValueError("目标路径不能位于已有记录目录内")
    return directory


def record_directories(root: Path, *, is_record, max_depth: int = _MAX_SUBDIRS):
    """Walk only managed directories and do not recurse into individual records."""
    if root.is_symlink() or not root.is_dir():
        return
    for directory in sorted(root.iterdir()):
        if directory.is_symlink() or not directory.is_dir():
            continue
        if is_record(directory):
            yield directory
        elif max_depth and _valid_subdir(directory.name):
            yield from record_directories(directory, is_record=is_record, max_depth=max_depth - 1)
