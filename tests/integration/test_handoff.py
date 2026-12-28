"""M1 handoff: three independently owned fixtures describe the same exchange."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_personal_learning_handoff():
    def sample(name):
        return json.loads((ROOT / f"fixtures/m2/{name}.json").read_text(encoding="utf-8"))

    web, server, ai = map(sample, ["web", "assessment", "learning"])
    assert web["version"] == server["version"] == ai["version"] == "0.3"
    assert web["withCitation"] == ai["tutor"]["events"]
    assert web["historical"] == ai["tutor"]["historical"]
    assert web["resend"] == ai["tutor"]["retry"]
    assert web["offlineCard"] == server["selfCard"]
    assert web["reviewsAt1909"] == server["reviewsBeforeDue"]
    assert web["reviewsAt1910"] == server["reviewsAtDue"]
    assert web["coach"]["pendingCard"] == ai["coach"]["waiting"]["pendingCard"] == server["publicCard"]
    assert server["savedEvent"] == ai["coach"]["savedEvent"]
    assert web["afterSubmission"]["feedback"] == server["feedback"]
    assert web["afterSubmission"]["submit"] == server["submit"]
    assert web["afterSubmission"]["coach"] == ai["coach"]["afterObservation"]
