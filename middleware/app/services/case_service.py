"""Cas d'usage appelés par l'API : créer un cas, consulter l'historique, vérifier."""
from typing import Any, Optional

from ..clients.base import CordaClient, HederaClient
from ..core.hashing import hash_pdf, hash_record
from ..core.proof_signing import ProofSigner, SignatureStatus
from ..core.pseudonymizer import new_case_id, pseudonymize
from ..core.storage import OffChainStore
from ..models import VerificationStatus
from ..modules.sync_manager import SyncManager
from ..modules.verification_service import compare
from ..security.document_gate import DocumentSecurityGate


class CaseService:
    def __init__(self, store: OffChainStore, corda: CordaClient, hedera: HederaClient,
                 sync: SyncManager, signer: ProofSigner,
                 document_security: DocumentSecurityGate | None = None):
        self.store, self.corda, self.hedera, self.sync = store, corda, hedera, sync
        self.signer = signer
        self.document_security = document_security or DocumentSecurityGate()

    def create_case(self, record: dict[str, Any], document_type: str = "MEDICAL_RECORD") -> dict:
        case_id, cleaned = pseudonymize(record)
        self.document_security.inspect_record(cleaned)
        document_hash = hash_record(cleaned)
        storage_ref = self.store.save(case_id, cleaned)
        tx_id = self.corda.record_case(case_id, document_hash, document_type, storage_ref)
        return {"case_id": case_id, "document_hash": document_hash, "corda_tx_id": tx_id}

    def register_pdf(self, pdf_data: bytes, filename: str,
                     category: str = "MEDICAL_RECORD") -> dict:
        if not pdf_data.startswith(b"%PDF-"):
            raise ValueError("Le fichier doit etre un PDF valide.")
        if len(pdf_data) > 10 * 1024 * 1024:
            raise ValueError("Le PDF ne doit pas depasser 10 MB.")
        self.document_security.inspect_pdf(pdf_data)

        case_id = new_case_id()
        document_hash = hash_pdf(pdf_data)
        storage_ref = self.store.save_pdf(case_id, pdf_data, filename)
        tx_id = self.corda.record_case(case_id, document_hash, category, storage_ref)
        self.sync.register_document(
            case_id, category, filename, storage_ref, document_hash
        )
        return {
            "case_id": case_id,
            "document_hash": document_hash,
            "corda_tx_id": tx_id,
            "storage_ref": storage_ref,
            "category": category,
        }

    def verify_pdf(self, case_id: str, pdf_data: bytes) -> dict:
        recomputed = hash_pdf(pdf_data) if pdf_data.startswith(b"%PDF-") else None
        return self._verify(case_id, recomputed)

    def history(self, case_id: str) -> list[dict]:
        return self.sync.history(case_id)

    def verify(self, case_id: str) -> dict:
        doc = self.store.load(case_id)
        return self._verify(case_id, hash_record(doc) if doc else None)

    def _verify(self, case_id: str, recomputed: Optional[str]) -> dict:
        state = self.corda.get_state(case_id)
        corda_hash = state["document_hash"] if state else None

        row = self.sync.latest_published(case_id)
        message = self.hedera.get_message(row["hedera_sequence"]) if row else None
        proof, signature = self.signer.unwrap(message) if message else (None, None)
        hedera_hash = proof.get("document_hash") if proof else None

        status: VerificationStatus = compare(corda_hash, hedera_hash, recomputed)
        if signature is not None and signature != SignatureStatus.VALID:
            status = VerificationStatus.INCONSISTENT  # preuve non émise par le middleware
        return {
            "case_id": case_id,
            "status": status.value,
            "corda_hash": corda_hash,
            "hedera_hash": hedera_hash,
            "recomputed_hash": recomputed,
            "proof_signature": signature.value if signature else None,
            "corda_tx_id": state["tx_id"] if state else None,
            "hedera_sequence": row["hedera_sequence"] if row else None,
        }
