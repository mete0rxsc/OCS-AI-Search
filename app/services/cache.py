from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from app.core.config import DATA_ROOT
from app.schemas.ocs import OCSQueryRequest

CACHE_PATH = DATA_ROOT / "questions.sqlite3"
PAGE_SIZE = 10


@dataclass(frozen=True)
class CacheRecord:
    key: str
    title: str | None
    answer: str
    accessed: int
    options: tuple[str, ...] = ()
    selected: tuple[str, ...] = ()

    @property
    def display_answer(self):
        return f"{self.answer} · {'、'.join(self.selected)}" if self.selected else self.answer


def option_texts(raw) -> tuple[str, ...]:
    if isinstance(raw, str):
        raw = raw.strip()
        if raw.startswith("["):
            try:
                raw = json.loads(raw)
            except ValueError:
                pass
        if isinstance(raw, str):
            raw = raw.splitlines()
    if not isinstance(raw, (tuple, list)) or not all(isinstance(x, (str, int, float)) for x in raw):
        return ()
    items = tuple(str(x).strip() for x in raw)
    if any("data:image/" in item.lower() for item in items):
        return ()
    if not items or len(items) > 26 or not all(items):
        return ()
    stripped = tuple(
        re.sub(rf"^{chr(65 + i)}[.．、:：)）]\s*", "", x, flags=re.I) for i, x in enumerate(items)
    )
    return stripped if all(x and x != y for x, y in zip(stripped, items)) else items


def selection(options, answer):
    if not options or not re.fullmatch(r"[A-Z](?:#[A-Z])*", answer.upper()):
        return ()
    indices = [ord(letter) - 65 for letter in answer.upper().split("#")]
    if max(indices) >= len(options) or len(set(indices)) != len(indices):
        return ()
    return tuple(options[i] for i in indices)


def edit_answer(path: Path, record: CacheRecord, answer: str) -> bool:
    answer = answer.strip()
    if not answer:
        raise ValueError("答案不能为空")
    if record.selected:
        selected = selection(record.options, answer)
        if not selected:
            raise ValueError("请填写有效的选项标号，多选用 # 分隔")
        answer = answer.upper()
    else:
        selected = ()
    with (
        closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=0.25)
        ) as db,
        db,
    ):
        args = (answer, record.key, record.answer)
        if "selected" in _columns(db) and record.options:
            return (
                db.execute(
                    "UPDATE answers SET selected=?, answer=? WHERE id=? AND answer=?",
                    (json.dumps(selected, ensure_ascii=False), *args),
                ).rowcount
                == 1
            )
        return db.execute("UPDATE answers SET answer=? WHERE id=? AND answer=?", args).rowcount == 1


@dataclass(frozen=True)
class CachePage:
    number: int = 1
    total: int = 0
    records: tuple[CacheRecord, ...] = ()

    @property
    def pages(self) -> int:
        return max(1, (self.total + PAGE_SIZE - 1) // PAGE_SIZE)


def _columns(db):
    return {row[1] for row in db.execute("PRAGMA table_info(answers)")}


def preview_page(path: Path, number: int) -> CachePage:
    """Read a consistent page without creating a database or updating LRU timestamps."""
    if not path.exists():
        return CachePage()
    uri = path.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=0.1)) as db:
        db.execute("BEGIN")
        total = db.execute("SELECT count(*) FROM answers").fetchone()[0]
        number = min(max(1, number), CachePage(total=total).pages)
        # A disabled cache may still have the pre-preview schema.
        columns = _columns(db)
        title = "title" if "title" in columns else "NULL"
        extra = "options,selected" if "selected" in columns else "NULL,NULL"
        rows = db.execute(
            f"SELECT id, {title}, answer, accessed, {extra} FROM answers "
            "ORDER BY accessed DESC, rowid DESC LIMIT ? OFFSET ?",
            (PAGE_SIZE, (number - 1) * PAGE_SIZE),
        )
        return CachePage(
            number,
            total,
            tuple(
                CacheRecord(
                    *row[:4], tuple(json.loads(row[4] or "[]")), tuple(json.loads(row[5] or "[]"))
                )
                for row in rows
            ),
        )


def fingerprint(query: OCSQueryRequest, images: list[str]) -> str:
    fields = query.model_dump(exclude={"images"})
    fields["images"] = [hashlib.sha256(image.encode()).hexdigest() for image in images]
    payload = json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def cache_metadata(query, images):
    options = option_texts(query.options)
    kind = str(query.question_type or "").lower()
    match_key = None
    if (
        2 <= len(options) == len(set(options))
        and not images
        and not query.suggestion_options
        and (
            not kind
            or any(
                k in kind
                for k in (
                    "单选",
                    "多选",
                    "复选",
                    "single",
                    "multiple",
                    "multi-select",
                    "checkbox",
                    "radio",
                    "choice",
                )
            )
        )
        and not any(
            re.search(r"以上|上述|下列均|all of the above|none of the above|[A-Z]和[A-Z]", x, re.I)
            for x in options
        )
    ):
        canonical = query.model_copy(update={"options": sorted(options)})
        match_key = fingerprint(canonical, images)
    return options, match_key


class QuestionCache:
    def __init__(self, path: Path, limit: int) -> None:
        self.path = path
        self.limit = limit
        self._lock = asyncio.Lock()

    def _trim(self, db: sqlite3.Connection) -> None:
        db.execute(
            "DELETE FROM answers WHERE id IN (SELECT id FROM answers "
            "ORDER BY accessed DESC, rowid DESC LIMIT -1 OFFSET ?)",
            (self.limit,),
        )

    def initialize(self) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "CREATE TABLE IF NOT EXISTS answers "
                "(id TEXT PRIMARY KEY, answer TEXT NOT NULL, accessed INTEGER NOT NULL, title TEXT)"
            )
            columns = _columns(db)
            for name in ("title", "options", "selected", "match_key"):
                if name not in columns:
                    db.execute(f"ALTER TABLE answers ADD COLUMN {name} TEXT")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS option_match ON answers(match_key)")
            db.execute("CREATE INDEX IF NOT EXISTS recent ON answers(accessed)")
            self._trim(db)
            return db.execute("SELECT count(*) FROM answers").fetchone()[0]

    def _access(self, key, answer, title, options, match_key) -> str | None:
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            encoded = json.dumps(options, ensure_ascii=False)
            if answer is None:
                row = None
                if match_key:
                    row = db.execute(
                        "SELECT id,answer,selected FROM answers WHERE match_key=?", (match_key,)
                    ).fetchone()
                if row is None:
                    row = db.execute(
                        "SELECT id,answer,selected FROM answers WHERE id=?", (key,)
                    ).fetchone()
                if row is None:
                    return None
                entry, result, stored = row
                if entry != key:
                    chosen = json.loads(stored or "[]")
                    if not chosen or not set(chosen).issubset(options):
                        return None
                    result = "#".join(chr(65 + i) for i, x in enumerate(options) if x in chosen)
                elif stored is None and options:
                    chosen = selection(options, result)
                    db.execute(
                        "UPDATE answers SET options=?, selected=?, match_key=? WHERE id=?",
                        (
                            encoded,
                            json.dumps(chosen, ensure_ascii=False),
                            match_key if chosen else None,
                            key,
                        ),
                    )
                db.execute(
                    "UPDATE answers SET accessed=?, title=coalesce(title, ?) WHERE id=?",
                    (time.time_ns(), title, entry),
                )
                return result
            chosen = selection(options, answer)
            db.execute(
                "INSERT OR IGNORE INTO answers (id, answer, accessed, title, options, selected, match_key) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    answer,
                    time.time_ns(),
                    title,
                    encoded,
                    json.dumps(chosen, ensure_ascii=False),
                    match_key if chosen else None,
                ),
            )
            self._trim(db)
            return answer

    async def access(
        self,
        key: str,
        answer: str | None = None,
        *,
        title: str | None = None,
        options=(),
        match_key=None,
    ) -> str | None:
        async with self._lock:
            return await asyncio.to_thread(self._access, key, answer, title, options, match_key)
