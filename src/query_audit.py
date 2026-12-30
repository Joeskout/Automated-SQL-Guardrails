from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class AuditEntry:
    timestamp: str
    question_hash: str
    sql_fingerprint: str
    status: str  # "ok" | "error"
    latency_ms: float
    row_count: int | None
    cache_hit: bool
    error_category: str | None = None
    db_name: str | None = None


def _hash_text(text: str) -> str:
    normalized = " ".join(text.strip().lower().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]


def fingerprint_sql(sql: str | None) -> str:
    if not sql:
        return ""
    collapsed = re.sub(r"\s+", " ", sql.strip().lower())
    collapsed = re.sub(r"'[^']*'", "?", collapsed)
    collapsed = re.sub(r"\b\d+(?:\.\d+)?\b", "?", collapsed)
    return hashlib.sha256(collapsed.encode("utf-8")).hexdigest()[:12]


def classify_error(exc: BaseException | str | None) -> str:
    if exc is None:
        return "unknown_error"
    text = str(exc).lower()
    if any(k in text for k in ("authorizer", "read-only", "guardrail", "ddl", "dml", "mutation")):
        return "guardrail_blocked"
    if "no such table" in text:
        return "missing_table"
    if "no such column" in text:
        return "missing_column"
    if "syntax error" in text:
        return "sql_syntax"
    if "timeout" in text or "locked" in text:
        return "db_busy_or_timeout"
    if any(k in text for k in ("quota", "rate limit", "429", "api key", "genai")):
        return "llm_or_quota"
    return "execution_error"


class QueryAuditLogger:
    """Append-only JSONL audit logger for NL-to-SQL runs."""

    def __init__(self, log_path: Path | str = Path("outputs/query_audit.jsonl")) -> None:
        self.log_path = Path(log_path)

    def record(
        self,
        *,
        question: str,
        sql: str | None = None,
        status: str = "ok",
        latency_ms: float = 0.0,
        row_count: int | None = None,
        cache_hit: bool = False,
        error: BaseException | str | None = None,
        db_name: str | None = None,
    ) -> AuditEntry:
        error_category = None if status == "ok" else classify_error(error)
        entry = AuditEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            question_hash=_hash_text(question),
            sql_fingerprint=fingerprint_sql(sql),
            status=status,
            latency_ms=round(max(0.0, float(latency_ms)), 2),
            row_count=None if status != "ok" else row_count,
            cache_hit=bool(cache_hit),
            error_category=error_category,
            db_name=db_name,
        )
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(entry), sort_keys=True) + "\n")
        return entry

    def load_entries(self, limit: int | None = None) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text(encoding="utf-8").splitlines()
        if limit is not None:
            lines = lines[-limit:]
        entries: list[dict[str, Any]] = []
        for line in lines:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
        return entries

    def summary(self) -> dict[str, Any]:
        entries = self.load_entries()
        total = len(entries)
        if total == 0:
            return {
                "total_runs": 0,
                "success_rate": 0.0,
                "cache_hit_rate": 0.0,
                "avg_latency_ms": 0.0,
                "total_rows": 0,
                "error_categories": {},
            }

        ok_count = sum(1 for e in entries if e.get("status") == "ok")
        cache_hits = sum(1 for e in entries if e.get("cache_hit") is True)
        latencies = [float(e.get("latency_ms", 0.0)) for e in entries]
        total_rows = sum(int(e["row_count"]) for e in entries if isinstance(e.get("row_count"), int))

        error_categories: dict[str, int] = {}
        for e in entries:
            cat = e.get("error_category")
            if cat:
                error_categories[cat] = error_categories.get(cat, 0) + 1

        return {
            "total_runs": total,
            "success_rate": round(ok_count / total, 4),
            "cache_hit_rate": round(cache_hits / total, 4),
            "avg_latency_ms": round(sum(latencies) / total, 2),
            "total_rows": total_rows,
            "error_categories": error_categories,
        }
