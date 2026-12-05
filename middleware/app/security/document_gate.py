"""Fail-closed document intake gate; no file is stored before both scans pass."""
import json
from dataclasses import dataclass

from .pdf_guard import PdfRejectedError, PdfSecurityAgent
from .privacy_guard import PrivacyGuardAgent


class DocumentSecurityRejected(ValueError):
    def __init__(self, finding_codes: tuple[str, ...]):
        super().__init__("Le document est bloque par les controles de securite.")
        self.finding_codes = finding_codes


@dataclass(frozen=True)
class DocumentSecurityResult:
    finding_codes: tuple[str, ...]


class DocumentSecurityGate:
    def __init__(self, pdf_agent: PdfSecurityAgent | None = None,
                 privacy_agent: PrivacyGuardAgent | None = None):
        self.pdf_agent = pdf_agent or PdfSecurityAgent()
        self.privacy_agent = privacy_agent or PrivacyGuardAgent()

    def inspect_pdf(self, data: bytes) -> DocumentSecurityResult:
        try:
            inspection = self.pdf_agent.inspect(data)
        except PdfRejectedError as exc:
            raise DocumentSecurityRejected(exc.finding_codes) from exc
        privacy_findings = self.privacy_agent.inspect(inspection.text)
        if privacy_findings:
            codes = tuple(
                f"PII_{finding.entity}" for finding in privacy_findings
            )
            raise DocumentSecurityRejected(codes)
        return DocumentSecurityResult(finding_codes=())

    def inspect_record(self, record: dict) -> DocumentSecurityResult:
        serialized = json.dumps(record, ensure_ascii=False, sort_keys=True)
        privacy_findings = self.privacy_agent.inspect(serialized)
        if privacy_findings:
            codes = tuple(
                f"PII_{finding.entity}" for finding in privacy_findings
            )
            raise DocumentSecurityRejected(codes)
        return DocumentSecurityResult(finding_codes=())
