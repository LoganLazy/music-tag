"""小工具共享目录扫描、统计和失败清单，字段范围由入口指定。"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from audio_tags import FIELDS
from history import ChangeBatch
from library import checked_path, list_audio
from scrape import process_file

OUTPUT_DIR = Path(__file__).resolve().parent
LABELS = {"ok": "完成", "partial": "部分", "review": "待确认",
          "fail": "失败", "skip": "跳过", "preview": "预览"}


def _read_manifest(root, manifest):
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or not isinstance(data.get("root"), str)
            or Path(data["root"]) != root or not isinstance(data.get("files"), list)):
        raise ValueError("失败清单无效或不属于该音乐库")
    files = []
    for name in data["files"]:
        if not isinstance(name, str) or Path(name).anchor or ".." in Path(name).parts:
            raise ValueError(f"清单路径无效：{name}")
        files.append(checked_path(str(root), str(root / name)))
    return list(dict.fromkeys(files))


def _retry_keyword(path):
    stem = re.sub(r"_(?:L|H|EM)$", "", Path(path).stem).replace("_", ".")
    artist, sep, title = stem.partition(" - ")
    if not sep:
        return stem
    # 只改搜索词，保留 Live、伴奏等版本信息；实际匹配仍校验原曲。
    return f"{title} {re.split('[,，]', artist)[0]}".strip()


def run(description, fields=FIELDS, *, allow_file=False, report=False, retry=False):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("root", help="目录或文件" if allow_file else "音乐库目录")
    parser.add_argument("--dry", action="store_true", help="只预览，不写入文件和报告")
    if retry:
        parser.add_argument("manifest", nargs="?", type=Path, default=OUTPUT_DIR / "fill_all_failed.json")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    try:
        if retry:
            files = _read_manifest(root, args.manifest)
        elif allow_file and not root.is_dir():
            root = root.parent
            files = [checked_path(str(root), str(Path(args.root).absolute()))]
        else:
            files = list_audio(str(root))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    stats = Counter()
    failed = []
    log = []
    journal = ChangeBatch(root)
    print(f"目录：{root}，共 {len(files)} 首" + ("（仅预览）" if args.dry else ""))
    for i, path in enumerate(files, 1):
        rel = Path(path).relative_to(root).as_posix()
        result = process_file(path, fields, dry=args.dry, keyword=_retry_keyword(path) if retry else None,
                              journal=journal)
        status = result["status"]
        stats[status] += 1
        line = f"[{i}/{len(files)}] {LABELS[status]}  {rel}  {result['msg']}"
        if result["missing"]:
            line += "  缺：" + ",".join(result["missing"])
        print(line, flush=True)
        if report and not args.dry:
            log.append(line)
            if status in ("fail", "partial", "review"):
                failed.append(rel)
    summary = " · ".join(f"{label} {stats[key]}" for key, label in LABELS.items()
                         if key != "preview" or args.dry)
    print(summary)
    if report and not args.dry:
        (OUTPUT_DIR / "fill_all.log").write_text("\n".join([str(root), *log, summary]) + "\n", encoding="utf-8")
        manifest = OUTPUT_DIR / "fill_all_failed.json"
        manifest.write_text(json.dumps({"root": str(root), "files": failed},
                                       ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"未完成清单：{manifest}")
