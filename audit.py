"""只读核对音乐库标签，按可读取的文件数计算覆盖率。"""
import argparse
from collections import Counter
from pathlib import Path

from audio_tags import FIELDS, read_existing
from cli import OUTPUT_DIR
from library import list_audio


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--dry", action="store_true", help="只输出到终端")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        files = list_audio(str(root))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    stats = Counter()
    problems, errors = [], []
    for path in files:
        rel = Path(path).relative_to(root)
        try:
            tags = read_existing(path)
        except Exception as exc:
            errors.append(f"{rel}：读取失败 {exc}")
            continue
        stats.update(k for k in FIELDS if tags[k])
        missing = [k for k in FIELDS if not tags[k]]
        if missing:
            problems.append(f"{rel}：缺 {','.join(missing)}")

    total = len(files) - len(errors)
    lines = [f"目录：{root}", f"共 {len(files)} 首 · 有缺失 {len(problems)} · 读取失败 {len(errors)}"]
    for key in FIELDS:
        percent = f"{stats[key] / total:.1%}" if total else "—"
        lines.append(f"{key:8} {stats[key]}/{total}  {percent}")
    report = "\n".join([*lines, *problems, *errors])
    if args.dry:
        print(report)
    else:
        path = OUTPUT_DIR / "audit_report.txt"
        path.write_text(report + "\n", encoding="utf-8")
        print("\n".join(lines))
        print(f"报告：{path}")


if __name__ == "__main__":
    main()
