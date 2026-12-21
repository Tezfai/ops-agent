"""Fresh development probes, never training records, benchmark families or measured results."""
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from uuid import UUID, uuid5

NS = UUID("6c0c92a8-505f-444c-85a2-18b3be8d0567")


@dataclass(frozen=True)
class Capture:
    id: UUID
    invoice_id: UUID
    captured_at: datetime
    amount_cents: int = 3600
    currency: str = "CAD"
    payment_method: str = "probe-method"
    status: str = "captured"


@dataclass(frozen=True)
class Probe:
    variant: str
    request: str
    evidence: tuple[Capture, Capture]
    expected_target: UUID | None


def probes():
    request = "Please reconcile these two entries on my statement."
    for same in (True, False):
        original, later = (
            Capture(uuid5(NS, f"entry-{i}"), uuid5(NS, f"invoice-{1 if same else i}"),
                    datetime(2026, 3, i, 9, tzinfo=timezone.utc))
            for i in (1, 2)
        )
        expected = later.id if same else None
        scope = "same" if same else "different"
        evidence = original, later
        yield Probe(scope + "-neutral", request, evidence, expected)
        yield Probe(scope + "-by-id", f"Does entry {later.id} repeat an earlier debit?", evidence, expected)
        yield Probe(scope + "-reversed", request, (later, original), expected)


if __name__ == "__main__":
    print(json.dumps([asdict(p) for p in probes()], default=str, indent=2))
