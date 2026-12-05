import io
import json
import tempfile
from pathlib import Path

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    TextStringObject,
)

from app.clients.mock import MockCordaClient, MockHederaClient
from app.core.proof_signing import ProofSigner
from app.core.storage import OffChainStore
from app.modules.sync_manager import SyncManager
from app.security.anomaly_agent import AnomalyDetectionAgent
from app.security.document_gate import DocumentSecurityGate, DocumentSecurityRejected
from app.security.incident_agent import OllamaIncidentAgent
from app.security.pdf_guard import PdfRejectedError, PdfSecurityAgent
from app.security.privacy_guard import PrivacyGuardAgent
from app.services.case_service import CaseService


def _pdf(text: str = "Fictional medical report without identifiers.", active=False) -> bytes:
    writer = PdfWriter()
    page = writer.add_blank_page(width=240, height=120)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): writer._add_object(font),
        }),
    })
    content = DecodedStreamObject()
    content.set_data(f"BT /F1 12 Tf 10 60 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(content)
    if active:
        writer._root_object[NameObject("/OpenAction")] = DictionaryObject({
            NameObject("/S"): NameObject("/JavaScript"),
            NameObject("/JS"): TextStringObject("app.alert('not executed')"),
        })
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def test_pdf_agent_rejects_active_javascript():
    with pytest.raises(PdfRejectedError) as error:
        PdfSecurityAgent().inspect(_pdf(active=True))
    assert "PDF_ACTIVE_CONTENT" in error.value.finding_codes


def test_privacy_guard_detects_identifiers_without_returning_values():
    findings = PrivacyGuardAgent().inspect(
        "Nom: Patient Fictif\nCIN: 12345678\nContact: person@example.test"
    )
    entities = {finding.entity for finding in findings}
    assert {"PERSON_LABELLED", "NATIONAL_ID", "EMAIL_ADDRESS"} <= entities
    assert all(not hasattr(finding, "value") for finding in findings)


def test_document_gate_blocks_pii_before_storage_or_corda():
    with tempfile.TemporaryDirectory() as temporary_directory:
        store = OffChainStore(temporary_directory)
        sync = SyncManager(":memory:")
        corda = MockCordaClient()
        case_service = CaseService(
            store,
            corda,
            MockHederaClient(),
            sync,
            ProofSigner.generate(),
            DocumentSecurityGate(),
        )
        before_events = len(corda.fetch_new_events())

        with pytest.raises(DocumentSecurityRejected) as error:
            case_service.register_pdf(_pdf("Nom: Patient Fictif"), "test.pdf")

        assert "PII_PERSON_LABELLED" in error.value.finding_codes
        assert len(corda.fetch_new_events()) == before_events
        assert sync.documents() == []


def test_document_gate_checks_json_after_pseudonymization():
    with tempfile.TemporaryDirectory() as temporary_directory:
        store = OffChainStore(temporary_directory)
        sync = SyncManager(":memory:")
        corda = MockCordaClient()
        case_service = CaseService(
            store,
            corda,
            MockHederaClient(),
            sync,
            ProofSigner.generate(),
            DocumentSecurityGate(),
        )

        with pytest.raises(DocumentSecurityRejected) as error:
            case_service.create_case({
                "clinician_contact": "person@example.test",
                "diagnostic": "fictional",
            })

        assert "PII_EMAIL_ADDRESS" in error.value.finding_codes
        assert corda.fetch_new_events() == []
        assert list(Path(temporary_directory).iterdir()) == []


def test_pdf_agent_rejects_unextractable_text():
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    output = io.BytesIO()
    writer.write(output)
    with pytest.raises(PdfRejectedError) as error:
        PdfSecurityAgent().inspect(output.getvalue())
    assert error.value.finding_codes == ("PDF_TEXT_UNAVAILABLE",)


def test_pdf_agent_fails_closed_when_scan_times_out():
    with pytest.raises(PdfRejectedError) as error:
        PdfSecurityAgent(timeout_s=0.001).inspect(_pdf())
    assert error.value.finding_codes == ("PDF_SCAN_TIMEOUT",)


def test_rule_anomaly_alert_is_persisted_and_deduplicated():
    sync = SyncManager(":memory:")
    agent = AnomalyDetectionAgent(sync)
    alerts = []
    for _ in range(10):
        alerts.extend(agent.record("upload", "SUCCESS"))

    assert any(alert["alert_type"] == "UPLOAD_BURST" for alert in alerts)
    assert len([item for item in sync.security_alerts()
                if item["alert_type"] == "UPLOAD_BURST"]) == 1


def test_isolation_forest_runs_after_a_local_baseline(monkeypatch):
    from app.security import anomaly_agent

    calls = {}

    class FakeIsolationForest:
        def __init__(self, **kwargs):
            pass

        def fit(self, vectors):
            calls["training_rows"] = len(vectors)

        def predict(self, vectors):
            return [-1]

        def decision_function(self, vectors):
            return [-0.25]

    monkeypatch.setattr(anomaly_agent, "IsolationForest", FakeIsolationForest)
    sync = SyncManager(":memory:")
    agent = AnomalyDetectionAgent(sync)
    alerts = []
    for _ in range(31):
        alerts.extend(agent.record("heartbeat", "OK"))

    anomaly = next(
        alert for alert in alerts
        if alert["alert_type"] == "ISOLATION_FOREST_ANOMALY"
    )
    assert calls["training_rows"] == 30
    assert anomaly["details"]["baseline_events"] == 30


def test_ollama_incident_agent_sends_only_allowlisted_evidence():
    sync = SyncManager(":memory:")
    report = {
        "summary": "Hashes differ; human review is advised.",
        "evidence": ["Corda and Hedera hashes differ."],
        "recommendations": ["Review the case before taking action."],
        "confidence": "high",
    }

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        prompt = payload["messages"][1]["content"]
        assert "PRIVATE MEDICAL TEXT" not in prompt
        assert request.url.host == "127.0.0.1"
        return httpx.Response(
            200, json={"message": {"content": json.dumps(report)}}
        )

    agent = OllamaIncidentAgent(
        sync,
        "http://127.0.0.1:11434",
        "test-model",
        transport=httpx.MockTransport(respond),
    )
    incident_id = agent.investigate(
        "verification_inconsistent",
        {
            "case_id": "CASE-123456789ABC",
            "status": "INCONSISTENT",
            "medical_text": "PRIVATE MEDICAL TEXT",
            "corda_hash": "a" * 64,
        },
    )

    incident = sync.security_incident(incident_id)
    assert incident["status"] == "READY"
    assert incident["report"] == report


def test_ollama_failure_is_saved_as_unavailable():
    sync = SyncManager(":memory:")

    def unavailable(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    agent = OllamaIncidentAgent(
        sync,
        "http://localhost:11434",
        "test-model",
        transport=httpx.MockTransport(unavailable),
    )
    incident_id = agent.investigate(
        "verification_modified", {"case_id": "CASE-123456789ABC"}
    )

    incident = sync.security_incident(incident_id)
    assert incident["status"] == "UNAVAILABLE"
    assert incident["report"]["error"]


def test_ollama_agent_rejects_remote_provider_urls():
    with pytest.raises(ValueError, match="serveur local"):
        OllamaIncidentAgent(
            SyncManager(":memory:"),
            "https://example.invalid",
            "test-model",
        )


def test_security_read_routes_require_admin_key(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("USE_MOCKS", "true")
    monkeypatch.setenv("SYNC_DB_PATH", ":memory:")
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path))
    monkeypatch.setenv("SECURITY_ADMIN_KEY", "local-test-key")
    monkeypatch.delenv("PROOF_SIGNING_KEY", raising=False)

    import importlib
    import app.main

    app_module = importlib.reload(app.main)
    monkeypatch.setattr(
        app_module.incident_agent,
        "investigate",
        lambda trigger, evidence: "test-incident",
    )
    with TestClient(app_module.app) as client:
        assert client.get("/security/alerts").status_code == 403
        response = client.get(
            "/security/alerts",
            headers={"X-Security-Admin-Key": "local-test-key"},
        )
        assert response.status_code == 200
        assert response.json() == []
        blocked = client.post(
            "/documents",
            files={
                "file": (
                    "fictional.pdf",
                    _pdf("Nom: Patient Fictif"),
                    "application/pdf",
                ),
            },
        )
        assert blocked.status_code == 422
        assert "PII_PERSON_LABELLED" in blocked.json()["detail"]["findings"]
        assert app_module.sync.documents() == []
