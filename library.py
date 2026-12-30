"""按字面路径扫描音乐库，隔离失败文件时重新检查目录边界。"""
import os
from contextlib import nullcontext
from pathlib import Path
import shutil
import threading

from audio_tags import SUPPORTED_EXTS, file_version

FAILED_DIR_NAME = "_未刮削成功"
_move_lock = threading.Lock()


def _root(root):
    if not root or not Path(root).is_dir():
        raise ValueError("目录不存在")
    root = Path(root).resolve()
    if FAILED_DIR_NAME in root.parts:
        raise ValueError("请选择隔离目录以外的音乐库")
    return root


def _link(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def list_audio(root):
    root = _root(root)
    files = []
    for folder, dirs, names in os.walk(root):
        base = Path(folder)
        dirs[:] = [d for d in dirs if d != FAILED_DIR_NAME and not _link(base / d)]
        for name in names:
            path = base / name
            if path.suffix.lower() in SUPPORTED_EXTS and not _link(path) and path.is_file():
                files.append(str(path))
    return sorted(files)


def checked_path(root, path):
    root = _root(root)
    file = Path(os.path.abspath(path))
    if not file.is_relative_to(root) or file.resolve() != file:
        raise ValueError("文件不在所选目录内或经过链接")
    if FAILED_DIR_NAME in file.relative_to(root).parts:
        raise ValueError("文件已在隔离目录中")
    if not file.is_file() or file.suffix.lower() not in SUPPORTED_EXTS:
        raise ValueError("文件不存在或格式不支持")
    return str(file)


def move_failed(root, paths, versions, *, journal=None):
    root = _root(root)
    dest = root / FAILED_DIR_NAME
    moved, errors = [], []
    with _move_lock:
        if _link(dest) or dest.resolve() != dest:
            return {"error": "隔离目录不能是链接"}
        dest.mkdir(exist_ok=True)
        for path in paths:
            try:
                source = Path(checked_path(root, path))
                if versions.get(path) != file_version(source):
                    raise ValueError("文件已变化，请重新扫描")
                target = dest / source.name
                n = 0
                while os.path.lexists(target):
                    n += 1
                    target = dest / f"{source.stem}_{n}{source.suffix}"
                with journal.record(source, versions[path], target=target) if journal else nullcontext():
                    shutil.move(str(source), str(target))
                moved.append({"path": str(source), "target": str(target)})
            except (ValueError, OSError) as exc:
                errors.append({"path": str(path), "msg": str(exc)})
    return {"moved": moved, "errors": errors, "dest": str(dest)}
