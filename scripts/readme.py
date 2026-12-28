"""``make readme``: write the tables of README.md from results/*.json. ``--check`` only compares."""

import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parent.parent


def _load(name: str) -> Any:
    return json.loads((ROOT / "results" / name).read_text(encoding="utf-8"))


def _cells(score: dict[str, Any]) -> str:
    return (
        f"{score['precision']:.2f} | {score['recall']:.2f} | {score['f1']:.2f} | "
        f"{score['tp']} / {score['fp']} / {score['fn']}"
    )


def bench() -> str:
    data, first = _load("bench.json"), _load("holdout-first-run.json")
    ours = first["tools"]["migrev"]
    advice = [data[part]["advice"] for part in ("open", "holdout")]
    ran = sum(a["ran"] for a in advice)
    tried = ran + sum(a["failed"] + a["rejected"] for a in advice)
    lines = [
        f"**On {first['dangerous'] + first['safe']} migrations kept hidden while the rules were "
        f"written, migrev caught {ours['tp']} of {first['dangerous']} dangerous ones, with "
        f"{ours['fp']} false alarm{'' if ours['fp'] == 1 else 's'}.**",
        "",
        "| Hidden set | Precision | Recall | F1 | TP / FP / FN |",
        "|---|---|---|---|---|",
        f"| migrev, first run | {_cells(ours)} |",
    ]
    if first["tools"]["migrev"] != data["holdout"]["tools"]["migrev"]:
        lines.append(f"| migrev, after the fix | {_cells(data['holdout']['tools']['migrev'])} |")
    others = [t for t in data["holdout"]["tools"] if t != "migrev"]
    lines += [f"| {tool} | {_cells(data['holdout']['tools'][tool])} |" for tool in others]
    lines += [
        "",
        f"| Open set ({data['open']['dangerous']} dangerous, {data['open']['safe']} safe) "
        "| Precision | Recall | F1 | TP / FP / FN |",
        "|---|---|---|---|---|",
        *(f"| {tool} | {_cells(s)} |" for tool, s in data["open"]["tools"].items()),
        "",
        f"The model's suggested migrations applied cleanly for {ran} of {tried} dangerous "
        f"migrations, on tables with {data['rows_per_table_for_advice']} rows. An explanation took "
        f"{advice[0]['median_latency_s']:.0f} to {advice[1]['median_latency_s']:.0f} s (medians of "
        f"the two sets) and cost ${advice[0]['mean_cost_usd']:.2f} to "
        f"${advice[1]['mean_cost_usd']:.2f} per migration at list price.",
        "",
        f"<sub>{data['date']}, `{data['command']}`, {data['hardware']}, "
        + ", ".join(f"{k} {v.split(' ')[0]}" for k, v in data["versions"].items())
        + f", {data['model']}.</sub>",
    ]
    return "\n".join(lines)


def locks() -> str:
    data = _load("locks.json")

    def wait(ms: float) -> str:
        return f"{ms / 1000:.1f} s" if ms >= 1000 else f"{ms:.0f} ms"

    def cell(variant: dict[str, Any]) -> str:
        each = variant["longest_write_ms_of_each_run"]
        return f"{wait(variant['longest_write_ms'])} ({wait(min(each))} to {wait(max(each))})"

    runs = len(data["scenarios"]["L001"]["naive"]["longest_write_ms_of_each_run"])
    return "\n".join(
        [
            f"Longest single write on a table of {data['rows'] / 1e6:g} million rows, while "
            f"{data['writers']} connections keep writing. Median of {runs} runs (lowest to "
            "highest).",
            "",
            "| Change | Naive migration | Suggested way |",
            "|---|---|---|",
            *(
                f"| {s['title']} ({rule}) | {cell(s['naive'])} | {cell(s['suggested'])} |"
                for rule, s in data["scenarios"].items()
            ),
            "",
            f"<sub>{data['date']}, `{data['command']}`, {data['hardware']}, "
            f"PostgreSQL {data['postgres'].split(' ')[0]}.</sub>",
        ]
    )


def render(text: str) -> str:
    for name, block in (("BENCH", bench()), ("LOCKS", locks())):
        start, end = f"<!-- {name}:START -->", f"<!-- {name}:END -->"
        pieces = re.split(f"({start}|{end})", text)
        if [p for p in pieces if p in (start, end)] != [start, end]:
            raise SystemExit(f"README.md must contain {start} and {end} once")
        text = f"{pieces[0]}{start}\n{block}\n{end}{pieces[4]}"
    return text


def main() -> None:
    path = ROOT / "README.md"
    current = path.read_text(encoding="utf-8")
    wanted = render(current)
    if "--check" in sys.argv and current != wanted:
        raise SystemExit("README.md does not match results/, run `make readme`")
    path.write_text(wanted, encoding="utf-8")


if __name__ == "__main__":
    main()
