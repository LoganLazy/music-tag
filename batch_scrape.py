"""批量补齐缺失的基础标签和封面，不改歌词。"""
from cli import run


if __name__ == "__main__":
    run(__doc__, ("title", "artist", "album", "year", "cover"))
