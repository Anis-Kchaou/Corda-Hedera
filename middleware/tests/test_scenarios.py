"""Les 4 scénarios de démonstration, avec les mocks (aucun réseau requis)."""
import io
import json
import tempfile

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.clients.mock import MockCordaClient, MockHederaClient
from app.core.proof_signing import ProofSigner
from app.core.storage import OffChainStore
from app.modules.pipeline import Pipeline
from app.modules.sync_manager import SyncManager
from app.services.case_service import CaseService

RECORD = {"nom": "Test", "prenom": "Fictif", "diagnostic": "grippe", "analyses": [1, 2, 3]}


def make_pdf() -> bytes:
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
    content.set_data(b"BT /F1 12 Tf 10 60 Td (Fictional report) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(content)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def make_env():
    store = OffChainStore(tempfile.mkdtemp())
    corda, hedera, sync = MockCordaClient(), MockHederaClient(), SyncManager(":memory:")
    signer = ProofSigner.generate()
    return (store, corda, hedera, sync, Pipeline(corda, hedera, sync, signer),
            CaseService(store, corda, hedera, sync, signer))


def test_scenario_1_valid():
    store, corda, hedera, sync, pipe, svc = make_env()
    case = svc.create_case(RECORD)
    pipe.poll_once()
    result = svc.verify(case["case_id"])
    assert result["status"] == "VALID"
    assert result["proof_signature"] == "VALID"
    assert result["corda_hash"] == result["hedera_hash"] == result["recomputed_hash"]


def test_scenario_2_modified_file():
    store, corda, hedera, sync, pipe, svc = make_env()
    case = svc.create_case(RECORD)
    pipe.poll_once()
    doc = store.load(case["case_id"])
    doc["diagnostic"] = "autre"
    store.save(case["case_id"], doc)
    assert svc.verify(case["case_id"])["status"] == "MODIFIED"


def test_scenario_3_inconsistent_proof():
    store, corda, hedera, sync, pipe, svc = make_env()
    case = svc.create_case(RECORD)
    pipe.poll_once()
    seq = sync.latest_published(case["case_id"])["hedera_sequence"]
    hedera.tamper(seq, "f" * 64)
    result = svc.verify(case["case_id"])
    assert result["status"] == "INCONSISTENT"
    assert result["proof_signature"] == "INVALID"


def test_forged_proof_with_matching_hash_is_rejected():
    """Un attaquant recopie le bon hash mais signe avec sa propre clé."""
    store, corda, hedera, sync, pipe, svc = make_env()
    case = svc.create_case(RECORD)
    pipe.poll_once()
    seq = sync.latest_published(case["case_id"])["hedera_sequence"]
    genuine = json.loads(hedera._messages[seq])
    forged = ProofSigner.generate().wrap(json.dumps(genuine["proof"]))
    hedera._messages[seq] = forged
    result = svc.verify(case["case_id"])
    assert result["corda_hash"] == result["hedera_hash"] == result["recomputed_hash"]
    assert result["proof_signature"] == "INVALID"
    assert result["status"] == "INCONSISTENT"


def test_unsigned_proof_is_rejected():
    store, corda, hedera, sync, pipe, svc = make_env()
    case = svc.create_case(RECORD)
    pipe.poll_once()
    seq = sync.latest_published(case["case_id"])["hedera_sequence"]
    hedera._messages[seq] = json.dumps(json.loads(hedera._messages[seq])["proof"])
    result = svc.verify(case["case_id"])
    assert result["proof_signature"] == "UNSIGNED"
    assert result["status"] == "INCONSISTENT"


def test_scenario_4_hedera_outage_then_recovery():
    store, corda, hedera, sync, pipe, svc = make_env()
    hedera.available = False
    case = svc.create_case(RECORD)
    pipe.poll_once()
    assert len(sync.pending()) == 1                      # rien perdu, mis en attente
    assert svc.verify(case["case_id"])["status"] == "MISSING"
    hedera.available = True
    pipe.retry_pending()
    assert sync.pending() == []
    assert svc.verify(case["case_id"])["status"] == "VALID"


def test_invalid_event_is_rejected_not_published():
    from app.models import CordaEvent
    store, corda, hedera, sync, pipe, svc = make_env()
    pipe.handle_event(CordaEvent("tx1", "BAD", "nothex", "MEDICAL_RECORD", "CASE_CREATED", "2026-01-01T00:00:00+00:00"))
    assert sync.pending() == []
    assert sync.history("BAD")[0]["status"] == "REJECTED"


def test_duplicate_event_is_idempotent():
    store, corda, hedera, sync, pipe, svc = make_env()
    case = svc.create_case(RECORD)
    ev = corda.fetch_new_events()[0]
    pipe.handle_event(ev)
    pipe.handle_event(ev)
    assert len(sync.history(case["case_id"])) == 1


def test_pdf_registration_and_verification():
    store, corda, hedera, sync, pipe, svc = make_env()
    pdf = make_pdf()
    case = svc.register_pdf(pdf, "report.pdf", "Lab report")
    pipe.poll_once()

    assert case["case_id"].startswith("CASE-")
    assert len(case["document_hash"]) == 64
    assert store.load_pdf(case["case_id"]) == pdf
    assert svc.verify_pdf(case["case_id"], pdf)["status"] == "VALID"

    modified = pdf + b"\nmodified"
    assert svc.verify_pdf(case["case_id"], modified)["status"] == "MODIFIED"
