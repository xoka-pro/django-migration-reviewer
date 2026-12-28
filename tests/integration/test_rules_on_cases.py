"""The open cases must match their ground truth. The holdout is only counted by the benchmark."""

import pytest

from bench.project import load_cases, write_base, write_change
from migrev.cli import main
from migrev.model import Bundle, Severity
from migrev.rules.engine import analyze

from ..conftest import commit

pytestmark = pytest.mark.integration
OPEN = [c for c in load_cases() if not c.holdout]


@pytest.mark.parametrize("case", OPEN, ids=lambda c: c.id)
def test_open_case_matches_ground_truth(case, repo):
    write_base(case, repo)
    base = commit(repo)
    write_change(case, repo)
    out = repo / "bundle.json"
    assert main(["collect", "--base", base, "--project-dir", str(repo), "--out", str(out)]) == 0
    findings = analyze(Bundle.model_validate_json(out.read_text()))
    raised = sorted({f.rule_id for f in findings if f.severity is not Severity.INFO})
    assert raised == sorted(case.expected["rule_ids"])
    assert not [f for f in findings if f.severity is Severity.INFO]
