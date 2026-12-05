"""Synchronization Manager : table de correspondance tx Corda <-> preuve Hedera.

Sert aussi de file d'attente persistante : les lignes PENDING sont republiées
par retry_pending() quand Hedera redevient disponible (aucun événement perdu).
SQLite (stdlib) pour démarrer ; migrable vers PostgreSQL plus tard.
"""
import sqlite3
import threading
from datetime import datetime, timezone
import json
from typing import Optional

from ..models import CordaEvent, Proof, SyncStatus
from .proof_generator import proof_to_json

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sync (
    corda_tx_id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    proof_id TEXT,
    document_hash TEXT NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL,
    proof_json TEXT,
    hedera_sequence INTEGER,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL,
    published_at TEXT
)
"""

_DOCUMENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    case_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    filename TEXT NOT NULL,
    storage_ref TEXT NOT NULL,
    document_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""

_VERIFICATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS verifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL,
    status TEXT NOT NULL,
    recomputed_hash TEXT,
    corda_hash TEXT,
    hedera_hash TEXT,
    created_at TEXT NOT NULL
)
"""

_SECURITY_SCHEMA = """
CREATE TABLE IF NOT EXISTS security_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type TEXT NOT NULL,
    case_id TEXT,
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS security_events_created_at ON security_events(created_at);
CREATE TABLE IF NOT EXISTS security_alerts (
    alert_id TEXT PRIMARY KEY,
    alert_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    case_id TEXT,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS security_incidents (
    incident_id TEXT PRIMARY KEY,
    trigger TEXT NOT NULL,
    case_id TEXT,
    status TEXT NOT NULL,
    report_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SyncManager:
    def __init__(self, db_path: str = ":memory:"):
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute(_SCHEMA)
            self._conn.execute(_DOCUMENTS_SCHEMA)
            self._conn.execute(_VERIFICATION_SCHEMA)
            self._conn.executescript(_SECURITY_SCHEMA)
            self._conn.commit()

    def register_document(self, case_id: str, category: str, filename: str,
                          storage_ref: str, document_hash: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO documents "
                "(case_id, category, filename, storage_ref, document_hash, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (case_id, category, filename, storage_ref, document_hash, _now()),
            )
            self._conn.commit()

    def documents(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM documents ORDER BY created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def register(self, event: CordaEvent, proof: Proof) -> bool:
        """Enregistre un événement en PENDING. Retourne False s'il existe déjà (idempotent)."""
        with self._lock:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO sync (corda_tx_id, case_id, proof_id, document_hash, "
                "event_type, status, proof_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (event.tx_id, event.case_id, proof.proof_id, event.document_hash,
                 event.event_type, SyncStatus.PENDING.value, proof_to_json(proof), _now()),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def register_rejected(self, event: CordaEvent, reason: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO sync (corda_tx_id, case_id, document_hash, event_type, "
                "status, last_error, created_at) VALUES (?,?,?,?,?,?,?)",
                (event.tx_id, event.case_id, event.document_hash, event.event_type,
                 SyncStatus.REJECTED.value, reason, _now()),
            )
            self._conn.commit()

    def mark_published(self, tx_id: str, hedera_sequence: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE sync SET status=?, hedera_sequence=?, published_at=?, last_error=NULL "
                "WHERE corda_tx_id=?",
                (SyncStatus.PUBLISHED.value, hedera_sequence, _now(), tx_id),
            )
            self._conn.commit()

    def mark_failed_attempt(self, tx_id: str, error: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE sync SET attempts = attempts + 1, last_error=? WHERE corda_tx_id=?",
                (error, tx_id),
            )
            self._conn.commit()

    def pending(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM sync WHERE status=? ORDER BY created_at", (SyncStatus.PENDING.value,)
            ).fetchall()
        return [dict(r) for r in rows]

    def history(self, case_id: str) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM sync WHERE case_id=? ORDER BY created_at", (case_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def latest_published(self, case_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM sync WHERE case_id=? AND status=? ORDER BY created_at DESC LIMIT 1",
                (case_id, SyncStatus.PUBLISHED.value),
            ).fetchone()
        return dict(row) if row else None

    def stats(self) -> dict:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) AS count FROM sync GROUP BY status"
            ).fetchall()
            pending = self._conn.execute(
                "SELECT COUNT(*) AS count FROM sync WHERE status=?",
                (SyncStatus.PENDING.value,),
            ).fetchone()
            rejected = self._conn.execute(
                "SELECT COUNT(*) AS count FROM sync WHERE status=?",
                (SyncStatus.REJECTED.value,),
            ).fetchone()
            published = self._conn.execute(
                "SELECT COUNT(*) AS count FROM sync WHERE status=?",
                (SyncStatus.PUBLISHED.value,),
            ).fetchone()
        counts = {row["status"]: row["count"] for row in rows}
        return {
            "pending": pending["count"],
            "rejected": rejected["count"],
            "published": published["count"],
            "total": sum(counts.values()),
            "counts": counts,
        }

    def queue(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT corda_tx_id, case_id, proof_id, document_hash, event_type, "
                "status, hedera_sequence, attempts, last_error, created_at, published_at "
                "FROM sync ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def register_verification(self, case_id: str, status: str,
                              recomputed_hash: Optional[str],
                              corda_hash: Optional[str],
                              hedera_hash: Optional[str]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO verifications "
                "(case_id, status, recomputed_hash, corda_hash, hedera_hash, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (case_id, status, recomputed_hash, corda_hash, hedera_hash, _now()),
            )
            self._conn.commit()

    def verification_history(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM verifications ORDER BY created_at DESC LIMIT ?",
                (max(limit, 1),),
            ).fetchall()
        return [dict(row) for row in rows]

    def latest_verification(self, case_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM verifications WHERE case_id=? "
                "ORDER BY created_at DESC LIMIT 1",
                (case_id,),
            ).fetchone()
        return dict(row) if row else None

    def record_security_event(self, event_type: str, case_id: Optional[str],
                              outcome: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO security_events (event_type, case_id, outcome, created_at) "
                "VALUES (?,?,?,?)",
                (event_type, case_id, outcome, _now()),
            )
            self._conn.commit()

    def security_events(self, limit: int = 1000) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, event_type, case_id, outcome, created_at "
                "FROM security_events ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 5000)),),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def register_security_alert(self, alert_id: str, alert_type: str, severity: str,
                                case_id: Optional[str], details: dict) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "INSERT OR IGNORE INTO security_alerts "
                "(alert_id, alert_type, severity, case_id, details_json, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (alert_id, alert_type, severity, case_id, json.dumps(details), _now()),
            )
            self._conn.commit()
            return cursor.rowcount == 1

    def security_alerts(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM security_alerts ORDER BY created_at DESC LIMIT ?",
                (max(1, min(limit, 1000)),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item.pop("details_json"))
            result.append(item)
        return result

    def create_security_incident(self, incident_id: str, trigger: str,
                                 case_id: Optional[str]) -> None:
        with self._lock:
            now = _now()
            self._conn.execute(
                "INSERT INTO security_incidents "
                "(incident_id, trigger, case_id, status, created_at, updated_at) "
                "VALUES (?,?,?,'PENDING',?,?)",
                (incident_id, trigger, case_id, now, now),
            )
            self._conn.commit()

    def update_security_incident(self, incident_id: str, status: str,
                                 report: dict) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE security_incidents SET status=?, report_json=?, updated_at=? "
                "WHERE incident_id=?",
                (status, json.dumps(report, ensure_ascii=False), _now(), incident_id),
            )
            self._conn.commit()

    def security_incidents(self, limit: int = 100) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM security_incidents ORDER BY created_at DESC LIMIT ?",
                (max(1, min(limit, 1000)),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["report"] = json.loads(item.pop("report_json")) if item["report_json"] else None
            result.append(item)
        return result

    def security_incident(self, incident_id: str) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM security_incidents WHERE incident_id=?",
                (incident_id,),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["report"] = json.loads(item.pop("report_json")) if item["report_json"] else None
        return item
