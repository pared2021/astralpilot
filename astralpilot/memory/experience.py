"""经验库：SQLite 持久化 (状态, 动作, 奖励, 后继状态) + 待标注队列 + Q 值表。

自我迭代的三条数据通路都落在这里：
1. `experience`：每一步的四元组，供离线重训与策略学习；
2. `labels`：伪标签（teacher=模板/OCR 高置信）与人工标注，供增量训练；
3. `qvalues`：界面图上的 Q(s,a)，供决策层在多个可行动作间做经验性选择。
"""

from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from astralpilot.core.logger import get_logger

log = get_logger("memory")

SCHEMA = """
CREATE TABLE IF NOT EXISTS experience (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    run_id TEXT,
    task_id TEXT,
    screen_id TEXT,
    next_screen_id TEXT,
    action_key TEXT,
    action_json TEXT,
    reward REAL,
    confidence REAL,
    known INTEGER,
    source TEXT,
    frame_path TEXT,
    meta TEXT
);
CREATE INDEX IF NOT EXISTS ix_exp_screen ON experience(screen_id, action_key);
CREATE INDEX IF NOT EXISTS ix_exp_run ON experience(run_id);

CREATE TABLE IF NOT EXISTS labels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    frame_path TEXT NOT NULL,
    screen_id TEXT NOT NULL,
    labels TEXT,
    kind TEXT NOT NULL,          -- pseudo | human | rule
    teacher TEXT,                -- template:0.98 / ocr:关键词 / nn:0.91
    confidence REAL,
    consumed INTEGER DEFAULT 0,
    meta TEXT
);
CREATE INDEX IF NOT EXISTS ix_labels_kind ON labels(kind, consumed);
CREATE INDEX IF NOT EXISTS ix_labels_screen ON labels(screen_id);

CREATE TABLE IF NOT EXISTS qvalues (
    screen_id TEXT NOT NULL,
    action_key TEXT NOT NULL,
    q REAL NOT NULL,
    n INTEGER NOT NULL DEFAULT 0,
    last_reward REAL,
    updated REAL,
    PRIMARY KEY (screen_id, action_key)
);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started REAL,
    finished REAL,
    task_id TEXT,
    status TEXT,
    steps INTEGER DEFAULT 0,
    reward REAL DEFAULT 0,
    metrics TEXT
);

CREATE TABLE IF NOT EXISTS model_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL,
    version TEXT,
    dataset_size INTEGER,
    val_acc REAL,
    val_f1 REAL,
    open_auroc REAL,
    open_fpr95 REAL,
    ood_threshold REAL,
    notes TEXT,
    path TEXT
);
"""


@dataclass
class LabelRecord:
    frame_path: str
    screen_id: str
    labels: str
    kind: str
    teacher: str = ""
    confidence: float = 1.0
    meta: dict[str, Any] | None = None


class ExperienceStore:
    def __init__(self, path: str | Path = "data/experience.db", *, read_only: bool = False) -> None:
        self.path = Path(path)
        self.read_only = bool(read_only)
        self._lock = threading.RLock()
        if self.read_only:
            if str(self.path) == ":memory:":
                raise ValueError("内存数据库不支持只读模式")
            uri = self.path.resolve().as_uri() + "?mode=ro"
            self._conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
            with self._lock:
                self._conn.executescript(SCHEMA)
                self._conn.commit()
        self._conn.row_factory = sqlite3.Row
        self._buffer: list[tuple[Any, ...]] = []
        self.run_id = f"run_{int(time.time())}"

    def close(self) -> None:
        with self._lock:
            self.flush()
            try:
                self._conn.close()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ #
    def flush(self) -> int:
        with self._lock:
            if not self._buffer:
                return 0
            self._conn.executemany(
                "INSERT INTO experience (ts,run_id,task_id,screen_id,next_screen_id,action_key,"
                "action_json,reward,confidence,known,source,frame_path,meta) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                self._buffer,
            )
            self._conn.commit()
            n = len(self._buffer)
            self._buffer.clear()
            return n

    def add(self, *, screen_id: str, action_key: str, reward: float, next_screen_id: str = "",
            confidence: float = 0.0, known: bool = True, task_id: str = "", source: str = "",
            action_json: dict[str, Any] | None = None, frame_path: str = "",
            meta: dict[str, Any] | None = None, run_id: str | None = None) -> None:
        row = (time.time(), run_id or self.run_id, task_id, screen_id, next_screen_id, action_key,
               json.dumps(action_json or {}, ensure_ascii=False), float(reward), float(confidence),
               1 if known else 0, source, frame_path, json.dumps(meta or {}, ensure_ascii=False))
        with self._lock:
            self._buffer.append(row)
            if len(self._buffer) >= 64:
                self.flush()

    # ------------------------------------------------------------------ #
    def add_label(self, rec: LabelRecord) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO labels (ts,frame_path,screen_id,labels,kind,teacher,confidence,meta) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (time.time(), rec.frame_path, rec.screen_id, rec.labels, rec.kind, rec.teacher,
                 rec.confidence, json.dumps(rec.meta or {}, ensure_ascii=False)),
            )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def human_frame_paths(self, limit: int = 100000) -> set[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT frame_path FROM labels WHERE kind='human' ORDER BY ts DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return {str(row["frame_path"]) for row in rows}

    def pending_labels(self, limit: int = 500, kinds: Sequence[str] = ("pseudo", "human")) -> list[sqlite3.Row]:
        q = "SELECT * FROM labels WHERE consumed=0 AND kind IN (%s) ORDER BY ts LIMIT ?" % ",".join("?" * len(kinds))
        with self._lock:
            return list(self._conn.execute(q, (*kinds, int(limit))))

    def export_pending_labels_jsonl(self, out_path: str | Path,
                                    kinds: Sequence[str] = ("human", "pseudo"),
                                    screen_id: str = "", limit: int = 500) -> dict[str, Any]:
        """只读导出待消费标注元数据；不复制图片、不消费标签。"""
        rows = self.pending_labels(limit=limit, kinds=kinds)
        if screen_id:
            rows = [row for row in rows if row["screen_id"] == screen_id]
        return self._export_label_rows_jsonl(out_path, rows)

    def human_labels(self, limit: int = 100000) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(
                "SELECT * FROM labels WHERE kind='human' ORDER BY ts DESC LIMIT ?",
                (int(limit),),
            ).fetchall())

    def export_human_labels_jsonl(self, out_path: str | Path,
                                  frame_paths: Iterable[str | Path] | None = None,
                                  limit: int = 100000) -> dict[str, Any]:
        """只读导出已保存人工标注；可按规范化后的画面路径筛选。"""
        rows = self.human_labels(limit=limit)
        if frame_paths is not None:
            allowed = {str(Path(path).resolve()) for path in frame_paths}
            rows = [row for row in rows if str(Path(row["frame_path"]).resolve()) in allowed]
        return self._export_label_rows_jsonl(out_path, rows)

    @staticmethod
    def _export_label_rows_jsonl(out_path: str | Path,
                                 rows: Sequence[sqlite3.Row]) -> dict[str, Any]:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".tmp")
        label_ids: list[int] = []
        missing: list[dict[str, Any]] = []
        try:
            with tmp.open("w", encoding="utf-8") as f:
                for row in rows:
                    frame = Path(row["frame_path"])
                    try:
                        data = frame.read_bytes()
                    except OSError as e:
                        missing.append({
                            "id": int(row["id"]),
                            "frame_path": str(frame),
                            "error": f"{type(e).__name__}: {e}",
                        })
                        continue
                    try:
                        meta = json.loads(row["meta"]) if row["meta"] else {}
                    except (TypeError, ValueError) as e:
                        meta = {"_parse_error": f"{type(e).__name__}: {e}"}
                    record = {
                        "id": int(row["id"]),
                        "kind": row["kind"],
                        "screen_id": row["screen_id"],
                        "labels": [name for name in (row["labels"] or "").split(";") if name],
                        "teacher": row["teacher"],
                        "confidence": float(row["confidence"] or 0.0),
                        "ts": float(row["ts"]),
                        "frame_path": str(frame.resolve()),
                        "frame_sha256": hashlib.sha256(data).hexdigest(),
                        "meta": meta,
                    }
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                    label_ids.append(int(row["id"]))
            tmp.replace(out)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
        return {
            "out": str(out),
            "written": len(label_ids),
            "label_ids": label_ids,
            "missing_frames": missing,
            "out_sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
            "consumed": False,
        }

    def mark_labels_consumed(self, ids: Iterable[int], consumed: bool = True) -> int:
        ids = list(ids)
        if not ids:
            return 0
        with self._lock, self._conn:
            self._conn.executemany("UPDATE labels SET consumed=? WHERE id=?",
                                   [(int(consumed), i) for i in ids])
        return len(ids)

    def label_stats(self) -> dict[str, Any]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT screen_id, kind, consumed, COUNT(*) AS n FROM labels GROUP BY screen_id, kind, consumed"
            ).fetchall()
        per_screen: dict[str, int] = {}
        per_kind: dict[str, int] = {}
        pending = 0
        for r in rows:
            per_screen[r["screen_id"]] = per_screen.get(r["screen_id"], 0) + r["n"]
            per_kind[r["kind"]] = per_kind.get(r["kind"], 0) + r["n"]
            if not r["consumed"] and r["kind"] in ("pseudo", "human"):
                pending += r["n"]
        return {"total": sum(per_screen.values()), "pending": pending,
                "per_screen": per_screen, "per_kind": per_kind}

    # ------------------------------------------------------------------ #
    def update_q(self, screen_id: str, action_key: str, reward: float, next_screen_id: str,
                 lr: float = 0.15, gamma: float = 0.95) -> float:
        """TD(0) 更新：Q(s,a) <- Q(s,a) + lr * [r + gamma * max_a' Q(s',a') - Q(s,a)]。"""
        with self._lock:
            row = self._conn.execute("SELECT q,n FROM qvalues WHERE screen_id=? AND action_key=?",
                                     (screen_id, action_key)).fetchone()
            q = float(row["q"]) if row else 0.0
            n = int(row["n"]) if row else 0
            nxt = self._conn.execute("SELECT MAX(q) AS m FROM qvalues WHERE screen_id=?",
                                     (next_screen_id,)).fetchone()
            q_next = float(nxt["m"]) if (nxt and nxt["m"] is not None) else 0.0
            target = reward + gamma * q_next
            new_q = q + lr * (target - q)
            self._conn.execute(
                "INSERT INTO qvalues (screen_id,action_key,q,n,last_reward,updated) VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(screen_id,action_key) DO UPDATE SET q=excluded.q, n=excluded.n, "
                "last_reward=excluded.last_reward, updated=excluded.updated",
                (screen_id, action_key, new_q, n + 1, reward, time.time()),
            )
            self._conn.commit()
            return new_q

    def q_table(self, screen_id: str | None = None) -> dict[str, dict[str, float]]:
        with self._lock:
            if screen_id:
                rows = self._conn.execute("SELECT * FROM qvalues WHERE screen_id=?", (screen_id,)).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM qvalues").fetchall()
        out: dict[str, dict[str, float]] = {}
        for r in rows:
            out.setdefault(r["screen_id"], {})[r["action_key"]] = round(float(r["q"]), 4)
        return out

    def best_action(self, screen_id: str, candidates: Sequence[str]) -> str | None:
        if not candidates:
            return None
        tbl = self.q_table(screen_id).get(screen_id, {})
        scored = [(c, tbl.get(c, 0.0)) for c in candidates]
        best = max(scored, key=lambda kv: kv[1])
        return best[0] if best[1] > 0 else None

    # ------------------------------------------------------------------ #
    def start_run(self, task_id: str, run_id: str | None = None) -> str:
        rid = run_id or f"run_{int(time.time()*1000)}"
        self.run_id = rid
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO runs (run_id,started,task_id,status,steps,reward) VALUES (?,?,?, 'running',0,0)",
                (rid, time.time(), task_id),
            )
            self._conn.commit()
        return rid

    def finish_run(self, status: str, steps: int, reward: float, metrics: dict[str, Any] | None = None) -> None:
        with self._lock:
            self.flush()
            self._conn.execute(
                "UPDATE runs SET finished=?, status=?, steps=?, reward=?, metrics=? WHERE run_id=?",
                (time.time(), status, steps, reward, json.dumps(metrics or {}, ensure_ascii=False), self.run_id),
            )
            self._conn.commit()

    # ------------------------------------------------------------------ #
    def record_model_version(self, report: dict[str, Any], path: str = "", notes: str = "") -> None:
        val = report.get("val", {}) or {}
        opens = report.get("open_set", {}) or {}
        ood = report.get("ood", {}) or {}
        with self._lock:
            self._conn.execute(
                "INSERT INTO model_versions (ts,version,dataset_size,val_acc,val_f1,open_auroc,open_fpr95,"
                "ood_threshold,notes,path) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (time.time(), report.get("trained_at", time.strftime("%Y%m%d-%H%M%S")),
                 int((report.get("dataset", {}) or {}).get("total", 0)),
                 float(val.get("acc", 0.0)), float(val.get("f1_macro_top1", val.get("f1_macro", 0.0))),
                 float(opens.get("auroc", 0.0)), float(opens.get("fpr95", 1.0)),
                 float(ood.get("threshold", 0.0)), notes, path or str(report.get("checkpoint", ""))),
            )
            self._conn.commit()

    def model_versions(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM model_versions ORDER BY ts DESC LIMIT 30").fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------ #
    def stats(self) -> dict[str, Any]:
        with self._lock:
            self.flush()
            n_exp = self._conn.execute("SELECT COUNT(*) c FROM experience").fetchone()["c"]
            n_lab = self._conn.execute("SELECT COUNT(*) c FROM labels").fetchone()["c"]
            n_q = self._conn.execute("SELECT COUNT(*) c FROM qvalues").fetchone()["c"]
            n_run = self._conn.execute("SELECT COUNT(*) c FROM runs").fetchone()["c"]
            avg_r = self._conn.execute("SELECT AVG(reward) a FROM experience").fetchone()["a"]
            runs = [dict(r) for r in self._conn.execute(
                "SELECT run_id,task_id,status,steps,reward,started,finished FROM runs ORDER BY started DESC LIMIT 10")]
        return {
            "path": str(self.path),
            "experience_rows": n_exp,
            "label_rows": n_lab,
            "q_rows": n_q,
            "runs": n_run,
            "avg_reward": round(float(avg_r), 4) if avg_r is not None else 0.0,
            "recent_runs": runs,
        }

    def export_training_set(self, out_dir: str | Path, min_confidence: float = 0.0,
                            consume: bool = True) -> dict[str, Any]:
        """导出待训练帧；只消费成功导出的 ID，consume=False 时保留待训练状态。"""
        out = Path(out_dir)
        (out / "images").mkdir(parents=True, exist_ok=True)
        rows = self.pending_labels(limit=100000)
        label_ids: list[int] = []
        missing = 0
        stamp = time.time_ns()
        # 重复导出到同一目录时保留既有 CSV 与图片，不覆盖上次导出的数据。
        with (out / "labels.csv").open("a", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            if f.tell() == 0:
                writer.writerow(["filename", "screen_id", "labels", "split", "source"])
            for r in rows:
                if not (float(r["confidence"] or 0) >= min_confidence):
                    continue
                try:
                    data = Path(r["frame_path"]).read_bytes()
                    stem = f"{r['kind']}_{r['id']:07d}_{stamp}"
                    suffix = 0
                    while True:
                        name = f"{stem}{'_' + str(suffix) if suffix else ''}.png"
                        dst = out / "images" / name
                        try:
                            image = dst.open("xb")
                        except FileExistsError:
                            suffix += 1
                            continue
                        with image as image_file:
                            image_file.write(data)
                        break
                except OSError:
                    missing += 1
                    continue
                labels = r["labels"] or r["screen_id"]
                writer.writerow([dst.name, r["screen_id"], labels, "train", f"db:{r['kind']}"])
                label_ids.append(r["id"])
        # CSV flush/close 失败也不消费任何标签，留待重试。
        if consume:
            self.mark_labels_consumed(label_ids)
        return {"written": len(label_ids), "missing_frames": missing,
                "out": str(out), "label_ids": label_ids}

    def to_dict(self) -> dict[str, Any]:
        return {"stats": self.stats(), "labels": self.label_stats(), "q": self.q_table()}
