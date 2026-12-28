"""``make bench``: compare three tools on the same migrations and write results/bench.json.

Holdout cases are only ever reported as totals.
"""

import argparse
import datetime
import json
import logging
import os
import platform
import statistics
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
from pathlib import Path
from typing import Any

import psycopg
import yaml
from testcontainers.community.postgres import PostgresContainer

from bench import tools
from bench.advice import ROWS, try_advice
from bench.project import BENCH, Case, load_cases, write_base, write_change
from migrev.advise.client import AnthropicClient, LLMClient, ReplayClient, SubscriptionClient
from migrev.advise.run import PROMPT_VERSION, advise
from migrev.advise.schema import CheckedAdvice, Reply
from migrev.config import Config
from migrev.model import Bundle
from migrev.rules.engine import analyze

ROOT = BENCH.parent
CASSETTES = BENCH / "cassettes"
RESULT = ROOT / "results" / "bench.json"
MIGREV, LINTER = "migrev", "django-migration-linter"
SQUAWK_ALL, SQUAWK_SAFETY = "squawk (all rules)", "squawk (safety rules)"
CRASHED = "crashed"  # migrev itself failed; always counts as a wrong answer
Flags = dict[str, list[str]]


def timed(function: Callable[[], list[str]]) -> tuple[list[str], float]:
    started = time.monotonic()
    return function(), time.monotonic() - started


def run_tools(case: Case, mapping: Any) -> tuple[Flags, dict[str, float], Bundle | None]:
    with tempfile.TemporaryDirectory() as tmp:
        project, bundle = Path(tmp, "project"), Path(tmp, "bundle.json")
        project.mkdir()
        write_base(case, project)
        base = tools.commit(project)
        write_change(case, project)
        try:
            ours, t_ours = timed(lambda: tools.migrev(project, base, bundle))
        except tools.ToolError:
            ours, t_ours = [CRASHED], 0.0
        lint, t_lint = timed(lambda: tools.linter(project))
        squawk, t_squawk = timed(lambda: tools.squawk(project))
        style = {tool: rules["not_counted"] for tool, rules in mapping.items()}
        flags = {
            MIGREV: ours,
            LINTER: [r for r in lint if r not in style[LINTER]],
            SQUAWK_ALL: squawk,
            SQUAWK_SAFETY: [r for r in squawk if r not in style["squawk"]],
        }
        seconds = {
            MIGREV: t_ours,
            LINTER: t_lint,
            SQUAWK_ALL: t_squawk,
            SQUAWK_SAFETY: t_squawk,
        }
        crashed = ours == [CRASHED]
        return flags, seconds, None if crashed else Bundle.model_validate_json(bundle.read_text())


def raised(rules: list[str], dangerous: bool) -> bool:
    if rules == [CRASHED]:
        # Red CI without a reason: a false alarm on a safe migration, a miss on a dangerous one.
        return not dangerous
    return bool(rules)


def score(pairs: list[tuple[bool, bool]]) -> dict[str, Any]:
    """``pairs`` holds (dangerous, flagged) for each migration."""
    count = Counter(pairs)
    tp, fp, fn = count[True, True], count[False, True], count[True, False]
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": count[False, False],
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "recall": round(tp / (tp + fn), 3) if tp + fn else None,
        "f1": round(2 * tp / (2 * tp + fp + fn), 3) if tp + fp + fn else None,
    }


def ask(bundles: dict[str, Bundle], client: LLMClient, model: str) -> dict[str, CheckedAdvice]:
    """Advice by case id. Stops asking when MAX_COST_USD is spent; answers so far are kept."""
    budget = float(os.environ.get("MAX_COST_USD") or 5)
    spent: list[float] = []

    def one(item: tuple[str, Bundle]) -> tuple[str, CheckedAdvice | None]:
        case_id, bundle = item
        answers = advise(
            bundle,
            analyze(bundle),
            client,
            model=model,
            postgres_version=tools.POSTGRES_MAJOR,
            max_cost_usd=budget - sum(spent),
        )
        spent.extend(a.usage.cost_usd for a in answers.values())
        return case_id, next(iter(answers.values()), None)

    with ThreadPoolExecutor(4) as pool:
        return {case_id: a for case_id, a in pool.map(one, bundles.items()) if a}


def confirm(missing: int, args: argparse.Namespace) -> None:
    recorded = [
        Reply.model_validate_json(p.read_text()).usage.cost_usd
        for p in (ROOT / "tests" / "cassettes").glob("*.json")
    ]
    estimate = missing * statistics.mean(recorded)
    billed = "billed to your API account" if args.llm == "api" else "not billed, uses plan limits"
    print(
        f"{missing} questions for {args.model}, about ${estimate:.2f} at list price ({billed}).",
        file=sys.stderr,
    )
    if not args.yes and input("Continue? [y/N] ").strip().lower() != "y":
        sys.exit("stopped, nothing was asked")


def summarize_advice(outcomes: list[str], answers: list[CheckedAdvice]) -> dict[str, Any]:
    count = Counter(outcomes)
    tried = count["ran"] + count["failed"] + count["rejected"]
    return {
        **{k: count[k] for k in ("ran", "failed", "rejected", "no_migration", "no_answer")},
        "share_that_ran": round(count["ran"] / tried, 3) if tried else None,
        "mean_cost_usd": round(statistics.mean(a.usage.cost_usd for a in answers), 4)
        if answers
        else None,
        "median_latency_s": round(statistics.median(a.usage.latency_s for a in answers), 1)
        if answers
        else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm", choices=["replay", "subscription", "api"], default="replay")
    parser.add_argument("--model", default=Config().model)
    parser.add_argument("--yes", action="store_true", help="do not ask before spending")
    parser.add_argument("--open-only", action="store_true", help="skip the holdout, write nothing")
    args = parser.parse_args()
    logging.getLogger("migrev").setLevel(logging.ERROR)
    mapping = yaml.safe_load((BENCH / "mapping.yaml").read_text())
    cases = [c for c in load_cases() if not (args.open_only and c.holdout)]

    with PostgresContainer(
        f"postgres:{tools.POSTGRES_MAJOR}", username="migrev", password="migrev"
    ) as container:
        tools.postgres_env(container)
        with psycopg.connect(application_name="migrev-bench") as db:
            server = db.info.parameter_status("server_version")

        flags: dict[str, Flags] = {}
        seconds: dict[str, dict[str, float]] = {}
        bundles: dict[str, Bundle] = {}
        for number, case in enumerate(cases, 1):
            flags[case.id], seconds[case.id], bundle = run_tools(case, mapping)
            if bundle:
                bundles[case.id] = bundle
            print(f"\rtools: {number}/{len(cases)}", end="", file=sys.stderr)
        print(file=sys.stderr)

        flagged = {i: b for i, b in bundles.items() if flags[i][MIGREV]}
        answers = ask(flagged, ReplayClient(CASSETTES), args.model)
        missing = {i: b for i, b in flagged.items() if i not in answers}
        if missing and args.llm != "replay":
            confirm(len(missing), args)
            source = AnthropicClient() if args.llm == "api" else SubscriptionClient()
            answers |= ask(missing, ReplayClient(CASSETTES, source), args.model)

        outcome: dict[str, tuple[str, str]] = {}
        for case in cases:
            if case.id in answers:
                with tempfile.TemporaryDirectory() as tmp:
                    outcome[case.id] = try_advice(case, answers[case.id], Path(tmp))
            elif case.id in flagged:
                outcome[case.id] = ("no_answer", "")
        print(f"advice: {len(answers)}/{len(flagged)} answered", file=sys.stderr)

    def split(holdout: bool) -> dict[str, Any]:
        part = [c for c in cases if c.holdout is holdout]
        return {
            "dangerous": sum(c.expected["dangerous"] for c in part),
            "safe": sum(not c.expected["dangerous"] for c in part),
            "tools": {
                tool: {
                    **score(
                        [
                            (
                                c.expected["dangerous"],
                                raised(flags[c.id][tool], c.expected["dangerous"]),
                            )
                            for c in part
                        ]
                    ),
                    "median_seconds": round(
                        statistics.median(seconds[c.id][tool] for c in part), 2
                    ),
                }
                for tool in (MIGREV, LINTER, SQUAWK_ALL, SQUAWK_SAFETY)
            },
            "migrev_crashes": sum(flags[c.id][MIGREV] == [CRASHED] for c in part),
            "migrev_exact_rule_ids": sum(
                flags[c.id][MIGREV] == sorted(c.expected["rule_ids"]) for c in part
            ),
            "advice": summarize_advice(
                [outcome[c.id][0] for c in part if c.id in outcome],
                [answers[c.id] for c in part if c.id in answers],
            ),
        }

    result = {
        "date": datetime.datetime.now(datetime.UTC).date().isoformat(),
        "command": "make bench",
        "versions": {
            "migrev": version("migration-reviewer"),
            "python": platform.python_version(),
            "django": version("django"),
            "postgres": server,
            LINTER: version("django-migration-linter"),
            "squawk": version("squawk-cli"),
        },
        "hardware": f"{platform.system()} {platform.machine()}, {os.cpu_count()} CPUs",
        "model": args.model,
        "prompt_version": PROMPT_VERSION,
        "rows_per_table_for_advice": ROWS,
        "open": split(False),
        "open_cases": {
            c.id: {
                "dangerous": c.expected["dangerous"],
                "fired": flags[c.id],
                **(
                    {"advice": outcome[c.id][0], "advice_problem": outcome[c.id][1]}
                    if c.id in outcome
                    else {}
                ),
            }
            for c in cases
            if not c.holdout
        },
    }
    if args.open_only:
        print(json.dumps(result, indent=2))
        return
    result["holdout"] = split(True)
    RESULT.parent.mkdir(exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2) + "\n")
    print(f"wrote {RESULT.relative_to(ROOT)}", file=sys.stderr)


if __name__ == "__main__":
    main()
