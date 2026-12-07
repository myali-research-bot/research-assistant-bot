"""One schema for a reference: what a source returned, what was compared, and what the engine concluded."""
from dataclasses import dataclass, field


@dataclass
class Record:
    """One bibliographic record as a source returned it. Never built from a model's answer."""
    source: str
    doi: str = ""
    title: str = ""
    authors: list = field(default_factory=list)
    year: int = 0
    venue: str = ""
    volume: str = ""
    issue: str = ""
    pages: str = ""
    type: str = ""
    retraction: str = "unknown"          # none_found | correction_or_concern | retracted | unknown
    raw: dict = field(default_factory=dict)

    def author_surnames(self):
        out = []
        for a in self.authors or []:
            a = (a or "").strip()
            if not a:
                continue
            out.append(a.split(",")[0].strip() if "," in a else a.split()[-1].strip())
        return [x for x in out if x]


@dataclass
class FieldCheck:
    field: str
    status: str                          # match | mismatch | unknown
    expected: str = ""
    found: str = ""

    def to_dict(self):
        return {"field": self.field, "status": self.status, "expected": self.expected, "found": self.found}


@dataclass
class QualityRecord:
    """The per-reference quality record of the brief (section 4.5). Stored next to the document, never printed."""
    reference: dict = field(default_factory=dict)
    status: str = "unverified"           # verified | single_source | unverified | rejected | retracted
    doi: str = ""
    verified_at: float = 0.0
    registration_agency: str = ""
    sources_agreeing: list = field(default_factory=list)
    sources_checked: list = field(default_factory=list)
    source_errors: list = field(default_factory=list)
    fields: list = field(default_factory=list)
    retraction: str = "unknown"
    flags: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    record: dict = field(default_factory=dict)

    def flag(self, name):
        if name not in self.flags:
            self.flags.append(name)

    def why(self, text):
        if text not in self.reasons:
            self.reasons.append(text)

    def accept_for_output(self):
        """Only a verified reference may enter a printed list (brief, section 4.2)."""
        return self.status == "verified"

    def to_dict(self):
        return {"reference": self.reference, "status": self.status, "doi": self.doi,
                "verified_at": self.verified_at, "registration_agency": self.registration_agency,
                "sources_agreeing": self.sources_agreeing, "sources_checked": self.sources_checked,
                "source_errors": self.source_errors, "fields": [f.to_dict() for f in self.fields],
                "retraction": self.retraction, "flags": self.flags, "reasons": self.reasons,
                "record": self.record}
