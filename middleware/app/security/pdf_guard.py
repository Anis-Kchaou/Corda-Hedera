"""Static inspection of uploaded PDFs before they are stored or registered."""
from dataclasses import dataclass
from io import BytesIO
import multiprocessing
from queue import Empty
from typing import Any

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject


_ACTIVE_KEYS = {
    "/AA",
    "/EmbeddedFile",
    "/EmbeddedFiles",
    "/JavaScript",
    "/JS",
    "/Launch",
    "/OpenAction",
    "/RichMedia",
    "/SubmitForm",
}


class PdfRejectedError(ValueError):
    def __init__(self, reason: str, finding_codes: tuple[str, ...] = ()):
        super().__init__(reason)
        self.finding_codes = finding_codes


@dataclass(frozen=True)
class PdfInspection:
    text: str
    finding_codes: tuple[str, ...]


class PdfSecurityAgent:
    def __init__(self, max_bytes: int = 10 * 1024 * 1024, max_pages: int = 250,
                 max_objects: int = 20_000, timeout_s: float = 10.0):
        self.max_bytes = max_bytes
        self.max_pages = max_pages
        self.max_objects = max_objects
        self.timeout_s = timeout_s

    def inspect(self, data: bytes) -> PdfInspection:
        if not data.startswith(b"%PDF-"):
            raise PdfRejectedError("Le fichier doit etre un PDF valide.", ("INVALID_PDF",))
        if len(data) > self.max_bytes:
            raise PdfRejectedError("Le PDF depasse la taille maximale.", ("PDF_TOO_LARGE",))

        context = multiprocessing.get_context("spawn")
        result_queue = context.Queue(maxsize=1)
        process = context.Process(
            target=_inspect_pdf_worker,
            args=(data, self.max_pages, self.max_objects, result_queue),
        )
        started = False
        try:
            process.start()
            started = True
            process.join(self.timeout_s)
            if process.is_alive():
                process.terminate()
                process.join()
                raise PdfRejectedError(
                    "L'analyse du PDF a depasse le delai autorise.",
                    ("PDF_SCAN_TIMEOUT",),
                )
            try:
                status, text, finding_codes, message = result_queue.get(timeout=1)
            except Empty as exc:
                raise PdfRejectedError(
                    "L'analyse du PDF s'est terminee sans resultat.",
                    ("PDF_SCAN_ERROR",),
                ) from exc
            if status != "OK":
                raise PdfRejectedError(message, finding_codes)
        except PdfRejectedError:
            raise
        except (OSError, RuntimeError) as exc:
            raise PdfRejectedError(
                "L'analyse isolee du PDF n'a pas pu demarrer.",
                ("PDF_SCAN_ERROR",),
            ) from exc
        finally:
            if started and process.is_alive():
                process.terminate()
                process.join()
            result_queue.close()

        if finding_codes:
            raise PdfRejectedError(
                "Le PDF contient des fonctionnalites actives ou des pieces jointes.",
                finding_codes,
            )
        if not text.strip():
            raise PdfRejectedError(
                "Aucun texte exploitable : une verification manuelle est requise.",
                ("PDF_TEXT_UNAVAILABLE",),
            )
        return PdfInspection(text=text, finding_codes=())

    def _inspect_local(self, data: bytes) -> PdfInspection:
        reader = PdfReader(BytesIO(data), strict=True)
        if reader.is_encrypted:
            raise PdfRejectedError(
                "Les PDFs chiffres doivent etre examines manuellement.",
                ("ENCRYPTED_PDF",),
            )
        if len(reader.pages) > self.max_pages:
            raise PdfRejectedError(
                "Le PDF depasse le nombre maximal de pages.",
                ("PDF_PAGE_LIMIT",),
            )
        finding_codes = self._find_active_content(reader.trailer)
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
        if len(text) > 2_000_000:
            raise PdfRejectedError(
                "Le texte extrait depasse la limite d'analyse.",
                ("PDF_TEXT_LIMIT",),
            )
        return PdfInspection(text=text, finding_codes=finding_codes)

    def _find_active_content(self, root: Any) -> tuple[str, ...]:
        findings: set[str] = set()
        visited: set[tuple[int, int]] = set()
        visited_objects = 0

        def walk(value: Any) -> None:
            nonlocal visited_objects
            if isinstance(value, IndirectObject):
                ref = (value.idnum, value.generation)
                if ref in visited:
                    return
                visited.add(ref)
                visited_objects += 1
                if visited_objects > self.max_objects:
                    raise PdfRejectedError(
                        "Le PDF depasse la limite d'objets analysables.",
                        ("PDF_OBJECT_LIMIT",),
                    )
                value = value.get_object()

            if isinstance(value, (DictionaryObject, dict)):
                for key, child in value.items():
                    key_name = str(key)
                    if key_name in _ACTIVE_KEYS:
                        findings.add("PDF_ACTIVE_CONTENT")
                    walk(child)
            elif isinstance(value, (ArrayObject, list, tuple)):
                for child in value:
                    walk(child)

        walk(root)
        return tuple(sorted(findings))


def _inspect_pdf_worker(data: bytes, max_pages: int, max_objects: int, result_queue) -> None:
    agent = PdfSecurityAgent(max_pages=max_pages, max_objects=max_objects)
    try:
        result = agent._inspect_local(data)
    except PdfRejectedError as exc:
        result_queue.put(("REJECTED", "", exc.finding_codes, str(exc)))
    except Exception:
        result_queue.put((
            "REJECTED",
            "",
            ("PDF_PARSE_ERROR",),
            "Le PDF n'a pas pu etre analyse en toute securite.",
        ))
    else:
        result_queue.put(("OK", result.text, result.finding_codes, ""))
