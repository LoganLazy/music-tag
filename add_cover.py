"""只补缺失的封面。"""
from cli import run


if __name__ == "__main__":
    run(__doc__, ("cover",), allow_file=True)
