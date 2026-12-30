"""本地撤销日志。每个音乐库独立列出批次，只接受记录 ID，不接受客户端恢复路径。"""
import argparse
from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
from uuid import UUID, uuid4

from audio_tags import SUPPORTED_EXTS, file_version, restore_tags, snapshot_tags
from library import FAILED_DIR_NAME, checked_path
from product import data_dir

DB_PATH = data_dir() / ".music-tag-history.sqlite3"


def _connect():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS changes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, root TEXT NOT NULL, batch TEXT NOT NULL,
        created TEXT DEFAULT (datetime('now', 'localtime')), path TEXT NOT NULL,
        target TEXT, fields TEXT NOT NULL, snapshot BLOB,
        previous TEXT NOT NULL, version TEXT, undone INTEGER DEFAULT 0,
        restoring INTEGER DEFAULT 0
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS by_root ON changes(root, id)")
    db.execute("CREATE INDEX IF NOT EXISTS by_version ON changes(version, id)")
    return db


class ChangeBatch:
    def __init__(self, root, batch=None):
        self.root = Path(root).resolve()
        self.batch = str(UUID(batch)) if batch else str(uuid4())

    @contextmanager
    def record(self, path, version, fields=(), *, target=None):
        source = Path(checked_path(self.root, path))
        rel = source.relative_to(self.root).as_posix()
        moved = target.relative_to(self.root).as_posix() if target else None
        snapshot = None if target else snapshot_tags(source)
        with closing(_connect()) as db:
            # 快照先落盘，再改文件。中断时没有写后版本的记录不能自动恢复。
            with db:
                entry = db.execute("""INSERT INTO changes
                    (root,batch,path,target,fields,snapshot,previous) VALUES (?,?,?,?,?,?,?)""",
                    (str(self.root), self.batch, rel, moved, ",".join(fields), snapshot, version))
            with db:
                db.execute("BEGIN IMMEDIATE")
                if file_version(source) != version:
                    raise ValueError("文件已变化，请重新扫描")
                if target and os.path.lexists(target):
                    raise FileExistsError("隔离目标已存在")
                yield
                db.execute("UPDATE changes SET version=? WHERE id=?",
                           (file_version(target or source), entry.lastrowid))


def entries(root):
    if not DB_PATH.exists():
        return []
    with closing(_connect()) as db:
        rows = db.execute("""SELECT id,batch,created,path,target,fields,undone,
                             (version IS NULL OR restoring) AS pending FROM changes
                             WHERE root=? ORDER BY id DESC""",
                          (str(Path(root).resolve()),))
        return [dict(row, fields=row["fields"].split(",") if row["fields"] else []) for row in rows]


def _undo_move(root, source, row):
    target = root / row["target"]
    if (target.parent != root / FAILED_DIR_NAME or target.resolve() != target
            or target.suffix.lower() != source.suffix.lower() or not target.is_file()):
        raise ValueError("隔离路径已变化或文件不存在")
    if os.path.lexists(source):
        raise FileExistsError("原路径已被占用")
    if file_version(target) != row["version"]:
        raise ValueError("隔离文件已变化")
    source.parent.mkdir(parents=True, exist_ok=True)
    # Windows rename 拒绝覆盖；POSIX 用排他创建的硬链接避免覆盖同名文件。
    if os.name == "nt":
        target.rename(source)
    else:
        os.link(target, source)
        target.unlink()


def _restore(db, root, entry_id):
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("""SELECT * FROM changes WHERE id=? AND root=?
                        AND undone=0 AND restoring=0 AND version IS NOT NULL""",
                     (entry_id, str(root))).fetchone()
    if not row:
        raise ValueError("记录不存在、已撤销或仍待核对")
    rel = Path(row["path"])
    source = root / rel
    if (rel.anchor or ".." in rel.parts or FAILED_DIR_NAME in rel.parts
            or source.suffix.lower() not in SUPPORTED_EXTS or source.resolve() != source):
        raise ValueError("原路径不在音乐库中或经过链接")
    # 文件系统和 SQLite 不能一起回滚，中断时留下待核对标记，不盲目再执行一次。
    db.execute("UPDATE changes SET restoring=1 WHERE id=?", (entry_id,))
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    try:
        if row["target"]:
            _undo_move(root, source, row)
        else:
            restore_tags(checked_path(root, source), row["snapshot"], row["version"])
    except Exception:
        db.execute("UPDATE changes SET restoring=0 WHERE id=?", (entry_id,))
        db.commit()
        raise
    db.execute("UPDATE changes SET undone=1, restoring=0, snapshot=NULL WHERE id=?", (entry_id,))
    # 版本含绝对路径。即使先扫父目录、再对单曲操作，也只衔接版本完全连续的记录。
    db.execute("""UPDATE changes SET version=? WHERE id=(
                  SELECT max(id) FROM changes WHERE version=? AND id<? AND undone=0 AND restoring=0)""",
               (file_version(source), row["previous"], entry_id))


def undo(root, ids):
    if not isinstance(ids, list) or not ids or any(type(i) is not int or i <= 0 for i in ids):
        raise ValueError("请选择要撤销的记录")
    root = Path(root).resolve(strict=True)
    if not DB_PATH.exists():
        raise ValueError("没有历史记录")
    restored, errors = [], []
    with closing(_connect()) as db:
        for entry_id in sorted(set(ids), reverse=True):
            try:
                with db:
                    _restore(db, root, entry_id)
                restored.append(entry_id)
            except Exception as exc:
                errors.append({"id": entry_id, "msg": str(exc)})
    return {"restored": restored, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description="查看或撤销指定音乐库的操作")
    parser.add_argument("root", type=Path)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--undo", type=int, nargs="+", metavar="ID", help="按记录编号撤销")
    actions.add_argument("--undo-last", action="store_true", help="撤销最近一个尚未完全撤销的批次")
    args = parser.parse_args()
    rows = entries(args.root)
    if not args.undo and not args.undo_last:
        for r in rows:
            detail = f"移至 {r['target']}" if r["target"] else ",".join(r["fields"])
            print(f"{r['id']}  {r['created']}  {r['batch'][:8]}  {r['path']}  {detail}",
                  "待核对" if r["pending"] else "已撤销" if r["undone"] else "")
        if not rows:
            print("暂无操作记录")
        return
    ids = args.undo
    if args.undo_last:
        latest = next((r for r in rows if not r["undone"]), None)
        if not latest:
            parser.error("没有可撤销的操作")
        ids = [r["id"] for r in rows if r["batch"] == latest["batch"] and not r["undone"]]
    result = undo(args.root, ids)
    print(f"已撤销 {len(result['restored'])} 项")
    for error in result["errors"]:
        print(f"记录 {error['id']}：{error['msg']}")
    if result["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
