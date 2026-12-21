from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from uuid import uuid4

from app.core.config import DATA_ROOT
from app.schemas.ocs import OCSQueryRequest

CACHE_PATH = DATA_ROOT / "questions.sqlite3"
PAGE_SIZE = 10


@dataclass(frozen=True)
class QuestionContext:
    question_type: str = ""
    suggestion_title: str = ""
    suggestion_options: tuple[str, ...] = ()
    unavailable: str = ""


@dataclass(frozen=True)
class PendingReview:
    id: str
    original: str
    answer: str
    model: str


@dataclass(frozen=True)
class CacheRecord:
    key: str
    title: str | None
    answer: str
    accessed: int
    options: tuple[str, ...] = ()
    selected: tuple[str, ...] = ()
    context: QuestionContext = QuestionContext()
    review: PendingReview | None = None

    @property
    def display_answer(self):
        return f"{self.answer} · {'、'.join(self.selected)}" if self.selected else self.answer

    @property
    def review_answer(self):
        if not self.review:
            return ""
        answer = self.review.answer
        chosen = selection(self.options, answer)
        return f"{answer} · {'、'.join(chosen)}" if chosen else answer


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


def _edit_answer(db, record: CacheRecord, answer: str) -> bool:
    answer = answer.strip()
    if not answer:
        raise ValueError("答案不能为空")
    if record.selected:
        selected = selection(record.options, answer)
        if not selected:
            raise ValueError("请填写有效的选项标号，多选用 # 分隔")
        answer = answer.upper()
    else:
        selected = selection(record.options, answer)
    columns = _columns(db)
    changes = {"answer": answer}
    if "selected" in columns and record.options:
        changes["selected"] = json.dumps(selected, ensure_ascii=False)
    if "review" in columns:
        changes["review"] = None
    setters = ", ".join(f"{name}=?" for name in changes)
    return (
        db.execute(
            f"UPDATE answers SET {setters} WHERE id=? AND answer=?",
            (*changes.values(), record.key, record.answer),
        ).rowcount
        == 1
    )


def _connect(path: Path, mode: str):
    return sqlite3.connect(path.resolve().as_uri() + f"?mode={mode}", uri=True, timeout=0.25)


def edit_answer(path: Path, record: CacheRecord, answer: str) -> bool:
    with closing(_connect(path, "rw")) as db, db:
        return _edit_answer(db, record, answer)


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


def _records(db, clause="", args=()):
    # A disabled cache may still use an older schema.
    columns = _columns(db)
    fields = ("title", "options", "selected", "context", "review")
    extra = ",".join(name if name in columns else "NULL" for name in fields)
    rows = db.execute(f"SELECT id,answer,accessed,{extra} FROM answers {clause}", args)
    for key, answer, accessed, title, options, selected, context, review in rows:
        info = json.loads(context or "{}")
        info["suggestion_options"] = tuple(info.get("suggestion_options", ()))
        pending = PendingReview(**json.loads(review)) if review else None
        yield CacheRecord(
            key,
            title,
            answer,
            accessed,
            tuple(json.loads(options or "[]")),
            tuple(json.loads(selected or "[]")),
            QuestionContext(**info),
            pending if pending and pending.original == answer else None,
        )


def cache_snapshot(path: Path) -> tuple[CacheRecord, ...]:
    if not path.exists():
        return ()
    with closing(_connect(path, "ro")) as db:
        db.execute("BEGIN")
        return tuple(_records(db, "ORDER BY accessed DESC, rowid DESC"))


def save_review(path: Path, record: CacheRecord, answer: str, model: str) -> bool:
    with closing(_connect(path, "rw")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = next(_records(db, "WHERE id=?", (record.key,)), None)
        if not current or current.review or replace(current, accessed=record.accessed) != record:
            return False
        if "review" not in _columns(db):
            db.execute("ALTER TABLE answers ADD COLUMN review TEXT")
        pending = PendingReview(uuid4().hex, record.answer, answer, model)
        db.execute(
            "UPDATE answers SET review=? WHERE id=?",
            (json.dumps(asdict(pending), ensure_ascii=False), record.key),
        )
        return True


def apply_reviews(path: Path, choices: dict[str, str]) -> None:
    """Resolve the selected local candidates atomically, including keep-original decisions."""
    with closing(_connect(path, "rw")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if "review" not in _columns(db):
            raise ValueError("当前题库没有待确认的差异。")
        pending = {r.review.id: r for r in _records(db, "WHERE review IS NOT NULL") if r.review}
        if not choices or choices.keys() - pending.keys():
            raise ValueError("部分差异已处理或记录已变更，请重新打开校验窗口。")
        for token, choice in choices.items():
            record = pending[token]
            if choice == "original":
                db.execute("UPDATE answers SET review=NULL WHERE id=?", (record.key,))
            elif choice == "review":
                if not _edit_answer(db, record, record.review.answer):
                    raise ValueError("记录已变更，请重新打开校验窗口。")
            else:
                raise ValueError("无效的答案选择")


def preview_page(path: Path, number: int) -> CachePage:
    """Read a consistent page without creating a database or updating LRU timestamps."""
    if not path.exists():
        return CachePage()
    with closing(_connect(path, "ro")) as db:
        db.execute("BEGIN")
        total = db.execute("SELECT count(*) FROM answers").fetchone()[0]
        number = min(max(1, number), CachePage(total=total).pages)
        records = _records(
            db,
            "ORDER BY accessed DESC, rowid DESC LIMIT ? OFFSET ?",
            (PAGE_SIZE, (number - 1) * PAGE_SIZE),
        )
        return CachePage(number, total, tuple(records))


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
    extra = option_texts(query.suggestion_options)
    unavailable = ""
    if images:
        unavailable = "图片未缓存"
    elif (query.options and query.options != "[]" and not options) or (
        query.suggestion_options and query.suggestion_options != "[]" and not extra
    ):
        unavailable = "选项不完整"
    context = QuestionContext(
        str(query.question_type or ""), query.suggestion_title or "", extra, unavailable
    )
    return options, match_key, context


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
            for name in ("title", "options", "selected", "match_key", "context", "review"):
                if name not in columns:
                    db.execute(f"ALTER TABLE answers ADD COLUMN {name} TEXT")
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS option_match ON answers(match_key)")
            db.execute("CREATE INDEX IF NOT EXISTS recent ON answers(accessed)")
            self._trim(db)
            return db.execute("SELECT count(*) FROM answers").fetchone()[0]

    def _access(self, key, answer, title, options, match_key, context) -> str | None:
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            encoded = json.dumps(options, ensure_ascii=False)
            info = json.dumps(asdict(context), ensure_ascii=False) if context else None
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
                    "UPDATE answers SET accessed=?, title=coalesce(title, ?), "
                    "context=CASE WHEN review IS NULL THEN coalesce(context, ?) ELSE context END "
                    "WHERE id=?",
                    (time.time_ns(), title, info, entry),
                )
                return result
            chosen = selection(options, answer)
            db.execute(
                "INSERT OR IGNORE INTO answers "
                "(id, answer, accessed, title, options, selected, match_key, context) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    answer,
                    time.time_ns(),
                    title,
                    encoded,
                    json.dumps(chosen, ensure_ascii=False),
                    match_key if chosen else None,
                    info,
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
        context: QuestionContext | None = None,
    ) -> str | None:
        async with self._lock:
            return await asyncio.to_thread(
                self._access, key, answer, title, options, match_key, context
            )
