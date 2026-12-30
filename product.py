"""源码、Windows 版本资源和交付包共用的产品信息。"""
import os
from pathlib import Path
import sys


NAME = "Music Tag"
VERSION = "1.0.0"
WEB_FILES = {
    "index.html": "text/html",
    "app.css": "text/css",
    "media.css": "text/css",
    "app.js": "text/javascript",
    "tasks.js": "text/javascript",
    "media.js": "text/javascript",
    "favicon.ico": "image/x-icon",
}


def data_dir():
    # 单文件版的 __file__ 指向进程退出时清除的临时解压目录。
    if getattr(sys, "frozen", False):
        parent = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        return Path(parent) / "MusicTag"
    return Path(__file__).resolve().parent
