"""Local Presidio pattern recognizers for common direct identifiers."""
import re
from dataclasses import dataclass

from presidio_analyzer import Pattern, PatternRecognizer


@dataclass(frozen=True)
class PrivacyFinding:
    entity: str
    count: int


class PrivacyGuardAgent:
    def __init__(self):
        self._recognizers = (
            PatternRecognizer(
                supported_entity="EMAIL_ADDRESS",
                patterns=[Pattern(
                    name="email",
                    regex=r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
                    score=0.85,
                )],
            ),
            PatternRecognizer(
                supported_entity="PHONE_NUMBER",
                patterns=[Pattern(
                    name="phone",
                    regex=r"(?<!\d)(?:\+?216[\s.-]?)?(?:[2459]\d{7}|[2459]\d(?:[\s.-]?\d){6})(?!\d)",
                    score=0.75,
                )],
            ),
            PatternRecognizer(
                supported_entity="NATIONAL_ID",
                patterns=[Pattern(
                    name="cin",
                    regex=r"(?i)(?:CIN|carte\s+nationale|national\s+id)\s*[:#-]?\s*\d{8}\b",
                    score=0.85,
                )],
            ),
            PatternRecognizer(
                supported_entity="DATE_OF_BIRTH",
                patterns=[Pattern(
                    name="date_of_birth",
                    regex=r"(?i)(?:date\s+de\s+naissance|né(?:e)?\s+le|birth\s+date|DOB)\s*[:#-]?\s*\d{1,2}[/-]\d{1,2}[/-]\d{2,4}",
                    score=0.85,
                )],
            ),
        )
        self._labelled_name = re.compile(
            r"(?im)^\s*(?:nom|pr[ée]nom|patient(?:e)?|name|first\s+name|last\s+name)"
            r"\s*[:#-]\s*\S.{1,79}$"
        )
        self._json_name = re.compile(
            r'(?i)"(?:nom|pr[ée]nom|patient(?:e)?|name|first_name|last_name)"'
            r'\s*:\s*"[^"\r\n]{2,80}"'
        )

    def inspect(self, text: str) -> tuple[PrivacyFinding, ...]:
        counts: dict[str, int] = {}
        for recognizer in self._recognizers:
            entity = recognizer.supported_entities[0]
            results = recognizer.analyze(text=text, entities=[entity])
            if results:
                counts[entity] = len(results)
        names = self._labelled_name.findall(text) + self._json_name.findall(text)
        if names:
            counts["PERSON_LABELLED"] = len(names)
        return tuple(
            PrivacyFinding(entity=entity, count=count)
            for entity, count in sorted(counts.items())
        )
