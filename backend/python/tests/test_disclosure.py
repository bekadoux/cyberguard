import pytest
from pydantic import ValidationError

from cyberguard_ai.schemas import Assessment


def test_legacy_and_screened_assessments():
    base = dict(triage={"model": "fixture"}, brief={
        "summary": "Fixture", "reported_facts": [], "unknowns": [],
        "follow_up_questions": [], "suggested_steps": [],
    })
    assert "disclosure" not in Assessment(**base).model_dump(mode="json")
    skipped = {"label": "not_scored", "reason": "outside_scope"}
    saved = Assessment(**base, disclosure=skipped).model_dump(mode="json")
    assert saved["disclosure"]["measures"] == []
    with pytest.raises(ValidationError):
        Assessment(**base, disclosure={**skipped, "score": 0.1})
    scored = dict(label="possible", model_version="fixture", score=0.42,
                  credentials_entered=False, risk_level="R1", priority="P3",
                  cost_ceiling="low", response_target="today", measures=[dict(
                      id="M06", type="investigation", title="Preserve evidence",
                      time="minutes", cost="low", reason="Evidence may be lost")])
    saved = Assessment(**base, disclosure=scored).model_dump(mode="json")
    assert saved["disclosure"]["schema_version"] == "1.0"
    assert saved["disclosure"]["score"] == 0.42
    with pytest.raises(ValidationError):
        Assessment(**base, disclosure={**scored, "score": 1.01})
