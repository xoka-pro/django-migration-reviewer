import json
import os
from pathlib import Path

import pytest

from migrev.model import Severity
from migrev.report import Review, github, markdown
from migrev.report import json as json_report
from migrev.rules.engine import analyze

from .factories import bundle, migration, op

SNAPSHOTS = Path(__file__).parent / "snapshots"
INDEX = 'CREATE INDEX "i" ON "shop_order" ("a")'


def make(*migrations):
    data = bundle(*migrations)
    return Review(data, analyze(data))


FULL = make(
    migration(
        op(INDEX, kind="AddIndex"),
        op('ALTER TABLE "shop_order" ADD CONSTRAINT "c" CHECK ("a" > 0)', kind="AddConstraint"),
        op("TRUNCATE shop_order", source='RunSQL("TRUNCATE shop_order", "")'),
    ),
    migration(op(INDEX, source="# migrev: ignore[L001] reason=ten rows\nx"), name="0003_b"),
)
CASES = {
    "full": FULL,
    "clean": make(migration(op("ANALYZE shop_order"))),
    "error": make(migration(name="0004_c", error="ValueError: boom"), migration(op(INDEX))),
}


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize(
    ("suffix", "render"),
    [("md", markdown.render), ("json", json_report.render)],
)
def test_snapshot(name, suffix, render):
    """Run with UPDATE_SNAPSHOTS=1 to accept a deliberate change."""
    path = SNAPSHOTS / f"{name}.{suffix}"
    text = render(CASES[name]).rstrip("\n") + "\n"
    if os.environ.get("UPDATE_SNAPSHOTS"):
        path.write_text(text)
    assert text == path.read_text()


def test_json_counts_only_active_findings():
    data = json.loads(json_report.render(FULL))
    assert data["counts"] == {"block": 1, "warn": 2, "info": 1}
    assert [f["rule_id"] for f in data["findings"] if f["suppressed"]] == ["L001"]


HOSTILE = "@octocat fixes #1 <img src=x> [a](http://evil.example) `x` **b** www.evil.example\n# h"


def test_escape_neutralises_everything_github_would_render():
    text = markdown.escape(HOSTILE)
    for forbidden in ("@octocat", "#1", "<img", "](", "http://", "www.", "\n"):
        assert forbidden not in text
    assert "\\*\\*b\\*\\*" in text


def test_hostile_bundle_cannot_inject_markup():
    table = '"@octocat <img src=x> [a](http://evil.example)"'
    review = make(
        migration(
            op(f"CREATE INDEX i ON {table} (a)"),
            op(f'ALTER TABLE {table} ALTER COLUMN "``` ```` @team" SET NOT NULL'),
            path="shop/`@octocat`\n## owned.py",
        ),
        migration(name="0009", error=HOSTILE),
    )
    text = github.render(review)
    outside_code = []
    fence = None
    for line in text.splitlines():
        if fence:
            fence = None if line == fence else fence
        elif line.startswith("```"):
            fence = line.removesuffix("python")
        else:
            outside_code.append(markdown.re.sub(r"`[^`]*`", "", line))
    assert fence is None
    visible = "\n".join(outside_code)
    assert "Safe way" in visible
    for forbidden in ("@octocat", "@team", "<img", "http://evil", "## owned"):
        assert forbidden not in visible


def test_long_values_are_shortened():
    assert len(markdown.escape("a" * 5000)) == 300
    assert markdown.code("") == "`?`"


def test_comment_fits_github_limit_and_says_what_is_missing():
    review = make(*(migration(op(INDEX), name=f"{i:04}") for i in range(300)))
    text = github.render(review)
    assert text.startswith("<!-- migrev -->\n## migrev: 300 blocking problems")
    assert 60_000 < len(text) <= 65_536
    assert "more findings not shown" in text
    assert text.count("<details>") == text.count("</details>")


def test_comment_with_too_many_errors_still_fits():
    review = make(*(migration(name=f"{i:04}", error="x" * 300) for i in range(300)))
    text = github.render(review)
    assert len(text) < 65_536
    assert "300 migrations could not be analysed" in text


def test_findings_are_ordered_by_severity():
    severities = [f.severity for f in FULL.active]
    text = markdown.render(FULL)
    assert Severity.INFO in severities
    assert text.index("BLOCK L001") < text.index("WARN L005") < text.index("INFO unparsed")
