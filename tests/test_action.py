"""Runs the scripts of action.yml with a stand-in for the GitHub CLI."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from .factories import bundle, migration, op

ROOT = Path(__file__).parent.parent
RISKY = bundle(migration(op('CREATE INDEX "i" ON "shop_order" ("a")')))
SAFE = bundle(migration(op("ANALYZE shop_order")))
GH = """#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
body = next((open(a[6:]).read() for a in args if a.startswith("body=@")), None)
method = args[args.index("-X") + 1] if "-X" in args else "GET"
path = next(a for a in args if a.startswith("repos/"))
with open(os.environ["GH_LOG"], "a") as log:
    log.write(json.dumps([method, path, body]) + "\\n")
if os.environ.get("GH_FAILS"):
    sys.exit("HTTP 403")
if method == "GET":
    print(os.environ.get("GH_COMMENTS", ""))
"""

pytestmark = pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")


@pytest.fixture
def review(tmp_path):
    work = tmp_path / "migrev"
    (work / "venv/bin").mkdir(parents=True)
    (work / "in").mkdir()
    program = work / "venv/bin/migrev"
    program.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m migrev.cli "$@"\n')
    program.chmod(0o755)
    gh = tmp_path / "bin/gh"
    gh.parent.mkdir()
    gh.write_text(GH)
    gh.chmod(0o755)

    def run(data, **env):
        if data is not None:
            (work / "in/bundle.json").write_text(data.model_dump_json())
        log, summary = tmp_path / "gh.log", tmp_path / "summary.md"
        log.write_text("")
        summary.write_text("")
        done = subprocess.run(
            ["bash", str(ROOT / "scripts/review.sh")],
            env={
                "PATH": f"{gh.parent}:{os.environ['PATH']}",
                "HOME": str(tmp_path),
                "RUNNER_TEMP": str(tmp_path),
                "GITHUB_STEP_SUMMARY": str(summary),
                "GITHUB_REPOSITORY": "me/shop",
                "HEAD_REPO": "me/shop",
                "PR_NUMBER": "7",
                "POSTGRES_VERSION": "17",
                "FAIL_ON": "block",
                "DISABLE": "",
                "LARGE_TABLES": "",
                "ANTHROPIC_API_KEY": "",
                "MODEL": "claude-sonnet-5-6",
                "MAX_COST_USD": "5",
                "GH_TOKEN": "t",
                "GH_LOG": str(log),
                **env,
            },
            capture_output=True,
            text=True,
        )
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        return done, [c for c in calls if c[0] != "GET"], summary.read_text()

    return run


def test_first_push_creates_the_comment(review):
    done, writes, summary = review(RISKY)
    assert done.returncode == 1, done.stderr
    assert [w[:2] for w in writes] == [["POST", "repos/me/shop/issues/7/comments"]]
    assert writes[0][2] == summary
    assert summary.startswith("<!-- migrev -->\n## migrev: 1 blocking problem")


def test_second_push_updates_it(review):
    done, writes, _ = review(SAFE, GH_COMMENTS="41\n42")
    assert done.returncode == 0, done.stderr
    assert [w[:2] for w in writes] == [["PATCH", "repos/me/shop/issues/comments/41"]]
    assert "no problems found" in writes[0][2]


def test_no_new_comment_without_migrations(review):
    assert review(bundle())[1] == []
    assert len(review(bundle(), GH_COMMENTS="41")[1]) == 1


def test_fork_gets_the_rules_in_the_summary(review):
    done, writes, summary = review(RISKY, HEAD_REPO="stranger/shop", ANTHROPIC_API_KEY="x")
    assert done.returncode == 1
    assert writes == []
    assert "BLOCK L001" in summary
    assert "no advice" not in done.stderr  # the model was not asked
    assert review(SAFE, HEAD_REPO="stranger/shop")[0].returncode == 0


def test_missing_bundle_is_never_green(review):
    done, writes, summary = review(None, GH_COMMENTS="41")
    assert done.returncode == 2
    assert "could not be analysed" in summary
    assert writes[0][0] == "PATCH"


def test_failed_comment_keeps_the_verdict(review):
    done, _, summary = review(SAFE, GH_FAILS="1")
    assert done.returncode == 0
    assert "::warning::" in done.stdout
    assert "no problems found" in summary


def test_inputs_reach_the_rules(review):
    assert review(RISKY, DISABLE="L001 L002")[0].returncode == 0
    warning = bundle(migration(op('ALTER TABLE "shop_order" ADD CONSTRAINT "c" CHECK ("a" > 0)')))
    assert review(warning)[0].returncode == 0
    assert review(warning, FAIL_ON="warn")[0].returncode == 1
    assert review(warning, LARGE_TABLES="shop_a shop_order")[0].returncode == 1


def test_the_bundle_cannot_give_commands_to_the_runner(review):
    done, _, _ = review(RISKY)
    first, *_ = done.stdout.splitlines()
    token = first.removeprefix("::stop-commands::")
    assert len(token) == 32
    assert f"::{token}::" in done.stdout


# The trust boundary


def test_collect_and_review_do_not_mix_privileges():
    jobs = yaml.safe_load((ROOT / "docs/workflow.yml").read_text())["jobs"]
    collect, review = jobs["collect"], jobs["review"]
    assert collect["permissions"] == {"contents": "read"}
    assert collect["steps"][0]["with"]["persist-credentials"] is False
    assert "secrets." not in json.dumps(collect)
    assert review["permissions"] == {"pull-requests": "write"}
    assert "checkout" not in json.dumps(review)


def test_action_keeps_secrets_out_of_collect_and_expressions_out_of_scripts():
    action = yaml.safe_load((ROOT / "action.yml").read_text())
    for step in action["runs"]["steps"]:
        assert "${{" not in step.get("run", "")
        if step.get("if") != "inputs.mode == 'review'":
            assert "api-key" not in json.dumps(step)
            assert "github-token" not in json.dumps(step)
        if "setup-uv" in step.get("uses", ""):
            assert step["with"]["enable-cache"] is False
