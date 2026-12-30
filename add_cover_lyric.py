"""只补缺失的封面和歌词。"""
from cli import run


if __name__ == "__main__":
    run(__doc__, ("cover", "lyric"), allow_file=True)
