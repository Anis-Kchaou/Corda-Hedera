"""Rule-based alerts with an Isolation Forest after a local baseline exists."""
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional

from sklearn.ensemble import IsolationForest

from ..modules.sync_manager import SyncManager


_INTEGRITY_FAILURES = {"MODIFIED", "INCONSISTENT", "ERROR"}


class AnomalyDetectionAgent:
    def __init__(self, sync: SyncManager):
        self.sync = sync
        self._model: Optional[IsolationForest] = None
        self._trained_through_id = 0

    def record(self, event_type: str, outcome: str,
               case_id: Optional[str] = None,
               finding_codes: tuple[str, ...] = ()) -> list[dict]:
        self.sync.record_security_event(event_type, case_id, outcome)
        events = self.sync.security_events()
        now = datetime.now(timezone.utc)
        recent_10m = [
            row for row in events
            if self._timestamp(row["created_at"]) >= now - timedelta(minutes=10)
        ]
        recent_hour = [
            row for row in events
            if self._timestamp(row["created_at"]) >= now - timedelta(hours=1)
        ]
        alerts = []
        upload_count = sum(row["event_type"] == "upload" for row in recent_10m)
        failure_count = sum(
            row["event_type"] == "verification"
            and row["outcome"] in _INTEGRITY_FAILURES
            for row in recent_10m
        )
        integrity_count = sum(
            row["event_type"] == "verification"
            and row["outcome"] in _INTEGRITY_FAILURES
            for row in recent_hour
        )

        if upload_count >= 10:
            alerts.append(self._alert(
                "UPLOAD_BURST", "HIGH", case_id,
                {"uploads_last_10m": upload_count}, now,
            ))
        if failure_count >= 5:
            alerts.append(self._alert(
                "VERIFICATION_FAILURE_BURST", "HIGH", case_id,
                {"failures_last_10m": failure_count}, now,
            ))
        if integrity_count >= 3:
            alerts.append(self._alert(
                "INTEGRITY_FAILURES", "MEDIUM", case_id,
                {"failures_last_hour": integrity_count}, now,
            ))
        if event_type in {"pdf_security_scan", "json_security_scan"} and outcome == "BLOCKED":
            alerts.append(self._alert(
                "DOCUMENT_BLOCKED", "HIGH", case_id,
                {
                    "finding_codes": list(finding_codes),
                    "reason": "A document failed the local security gate.",
                },
                now,
            ))

        model_alert = self._model_alert(events, now, case_id)
        if model_alert is not None:
            alerts.append(model_alert)
        return [alert for alert in alerts if alert]

    def _model_alert(self, events: list[dict], now: datetime,
                     case_id: Optional[str]) -> Optional[dict]:
        if len(events) < 31:
            return None
        training = events[:-1]
        if len(training) > 500:
            training = training[-500:]
        if (
            self._model is None
            or int(training[-1]["id"]) - self._trained_through_id >= 20
        ):
            vectors = [self._features(row, events) for row in training]
            self._model = IsolationForest(
                n_estimators=100, contamination=0.05, random_state=17
            )
            self._model.fit(vectors)
            self._trained_through_id = int(training[-1]["id"])
        current = self._features(events[-1], events)
        if self._model.predict([current])[0] != -1:
            return None
        score = float(self._model.decision_function([current])[0])
        return self._alert(
            "ISOLATION_FOREST_ANOMALY", "MEDIUM", case_id,
            {"decision_score": round(score, 4), "baseline_events": len(training)},
            now,
        )

    @staticmethod
    def _features(event: dict, events: list[dict]) -> list[float]:
        at = AnomalyDetectionAgent._timestamp(event["created_at"])
        start = at - timedelta(minutes=10)
        recent = [
            row for row in events
            if start <= AnomalyDetectionAgent._timestamp(row["created_at"]) <= at
        ]
        uploads = sum(row["event_type"] == "upload" for row in recent)
        failed = sum(
            row["event_type"] == "verification"
            and row["outcome"] in _INTEGRITY_FAILURES
            for row in recent
        )
        return [float(uploads), float(failed), float(at.hour)]

    def _alert(self, alert_type: str, severity: str, case_id: Optional[str],
               details: dict, now: datetime) -> dict:
        window = now.replace(minute=now.minute - now.minute % 10, second=0, microsecond=0)
        identity = f"{alert_type}|{case_id or 'global'}|{window.isoformat()}"
        alert_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        alert = {
            "alert_id": alert_id,
            "alert_type": alert_type,
            "severity": severity,
            "case_id": case_id,
            "details": details,
        }
        inserted = self.sync.register_security_alert(
            alert_id, alert_type, severity, case_id, details
        )
        return alert if inserted else {}

    @staticmethod
    def _timestamp(value: str) -> datetime:
        return datetime.fromisoformat(value).astimezone(timezone.utc)
