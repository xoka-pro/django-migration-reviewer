import re

import pytest

from bench.project import load_cases

CASES = load_cases()
RULES = set(
    "L001 L002 L003 L004 L005 L006 L007 R001 R002 "
    "D001 D002 C001 C002 P001 P002 P003 P004 S001".split()
)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_ground_truth_is_well_formed(case):
    expected = case.expected
    assert expected.keys() - {"apply_error"} == {"dangerous", "rule_ids", "why", "source"}
    assert set(expected["rule_ids"]) <= RULES
    assert expected["dangerous"] is bool(expected["rule_ids"])
    assert len(expected["why"].split()) >= 8
    assert re.match(r"https://(www\.postgresql\.org|docs\.djangoproject\.com)/", expected["source"])


@pytest.mark.parametrize(("holdout", "dangerous", "safe"), [(False, 20, 10), (True, 10, 5)])
def test_case_counts(holdout, dangerous, safe):
    flags = [c.expected["dangerous"] for c in CASES if c.holdout is holdout]
    assert (flags.count(True), flags.count(False)) == (dangerous, safe)


def test_every_rule_has_an_open_case():
    assert {r for c in CASES if not c.holdout for r in c.expected["rule_ids"]} == RULES
