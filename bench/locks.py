"""``make locks``: how long do writes wait, with the naive migration and with the suggested one?

Four writers update random rows without a break. The longest single write during the migration is
the pause that users would see. Writes results/locks.json and docs/locks.svg.
"""

import argparse
import datetime
import json
import os
import platform
import random
import statistics
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
from testcontainers.community.postgres import PostgresContainer

from bench import tools

ROOT = Path(__file__).parent.parent
WRITERS = 4
QUIET_SECONDS = 5
OPTIONS = (
    "-c statement_timeout=900s -c lock_timeout=900s -c idle_in_transaction_session_timeout=60s"
)
Step = str | Callable[[psycopg.Connection, int], None]


def backfill(db: psycopg.Connection, rows: int) -> None:
    for start in range(0, rows, 5000):
        db.execute(
            "UPDATE shop_order SET total_new = total WHERE id > %s AND id <= %s",
            (start, start + 5000),
        )


SCENARIOS: dict[str, dict[str, Any]] = {
    "L001": {
        "title": "Add an index",
        "naive": ["CREATE INDEX order_reference ON shop_order (reference)"],
        "suggested": ["CREATE INDEX CONCURRENTLY order_reference ON shop_order (reference)"],
    },
    "L006": {
        "title": "Make a column NOT NULL",
        "naive": ["ALTER TABLE shop_order ALTER COLUMN note SET NOT NULL"],
        "suggested": [
            "ALTER TABLE shop_order ADD CONSTRAINT note_set CHECK (note IS NOT NULL) NOT VALID",
            "ALTER TABLE shop_order VALIDATE CONSTRAINT note_set",
            "ALTER TABLE shop_order ALTER COLUMN note SET NOT NULL",
            "ALTER TABLE shop_order DROP CONSTRAINT note_set",
        ],
    },
    "R001": {
        "title": "Change integer to bigint",
        "naive": ["ALTER TABLE shop_order ALTER COLUMN total TYPE bigint"],
        "suggested": [
            "ALTER TABLE shop_order ADD COLUMN total_new bigint",
            "CREATE FUNCTION copy_total() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN NEW.total_new := NEW.total; RETURN NEW; END $$",
            "CREATE TRIGGER copy_total BEFORE INSERT OR UPDATE ON shop_order "
            "FOR EACH ROW EXECUTE FUNCTION copy_total()",
            backfill,
            "DROP TRIGGER copy_total ON shop_order",
            "ALTER TABLE shop_order DROP COLUMN total",
        ],
    },
}


def connect() -> psycopg.Connection:
    return psycopg.connect(autocommit=True, application_name="migrev-locks", options=OPTIONS)


def create_table(db: psycopg.Connection, rows: int) -> None:
    db.execute("DROP TABLE IF EXISTS shop_order")
    db.execute("DROP FUNCTION IF EXISTS copy_total")
    db.execute(
        "CREATE TABLE shop_order (id bigserial PRIMARY KEY, reference varchar(100) NOT NULL, "
        "total integer NOT NULL, status varchar(20) NOT NULL, note varchar(200))"
    )
    db.execute(
        "INSERT INTO shop_order (reference, total, status, note) "
        "SELECT md5(i::text), i %% 1000, 'new', 'note ' || i FROM generate_series(1, %s) i",
        (rows,),
    )
    db.execute("VACUUM ANALYZE shop_order")
    db.execute("CHECKPOINT")


def write_forever(rows: int, stop: threading.Event, log: list[tuple[float, float]]) -> None:
    with connect() as db:
        while not stop.is_set():
            started = time.monotonic()
            db.execute(
                "UPDATE shop_order SET status = 'paid' WHERE id = %s",
                (random.randint(1, rows),),
            )
            log.append((started, time.monotonic() - started))


def measure(db: psycopg.Connection, steps: list[Step], rows: int) -> dict[str, float]:
    stop = threading.Event()
    log: list[tuple[float, float]] = []
    errors: list[BaseException] = []

    def writer() -> None:
        try:
            write_forever(rows, stop, log)
        except BaseException as exc:
            errors.append(exc)

    writers = [threading.Thread(target=writer) for _ in range(WRITERS)]
    for thread in writers:
        thread.start()
    try:
        time.sleep(QUIET_SECONDS)
        started = time.monotonic()
        for step in steps:
            if callable(step):
                step(db, rows)
            else:
                db.execute(step)
        finished = time.monotonic()
        time.sleep(1)
    finally:
        stop.set()
        for thread in writers:
            thread.join()
    if errors:
        raise errors[0]
    # The first second is left out: connections and caches are cold.
    warm = min(begin for begin, _ in log) + 1
    before = [t for begin, t in log if warm < begin and begin + t < started]
    during = [t for begin, t in log if begin < finished and begin + t > started]
    return {
        "migration_s": round(finished - started, 2),
        "longest_write_ms": round(max(during) * 1000, 1),
        "longest_write_before_ms": round(max(before) * 1000, 1),
        "median_write_before_ms": round(statistics.median(before) * 1000, 2),
    }


def chart(result: dict[str, Any], path: Path) -> None:
    import matplotlib

    matplotlib.use("svg")
    from matplotlib import pyplot as plt

    ink, muted, blue, orange = "#191919", "#666666", "#257de0", "#f47230"
    plt.rcParams.update({"font.family": "sans-serif", "svg.hashsalt": "migrev"})
    figure, axis = plt.subplots(figsize=(8, 3.2), facecolor="#ffffff")
    names = list(result["scenarios"])
    for row, name in enumerate(reversed(names)):
        scenario = result["scenarios"][name]
        values = [scenario[v]["longest_write_ms"] for v in ("suggested", "naive")]
        axis.plot(values, [row, row], color="#d9d9d9", linewidth=2, zorder=1)
        for value, color, label in zip(
            values, (blue, orange), ("suggested migration", "naive migration"), strict=True
        ):
            axis.scatter(value, row, s=90, color=color, label=label if row == 0 else None, zorder=2)
            text = f"{value / 1000:.1f} s" if value >= 1000 else f"{value:.0f} ms"
            axis.annotate(
                text, (value, row), (0, 9), textcoords="offset points", ha="center", color=ink
            )
    axis.set_xscale("log")
    axis.margins(x=0.12)
    axis.set_yticks(
        range(len(names)),
        [f"{result['scenarios'][n]['title']} ({n})" for n in reversed(names)],
        color=ink,
    )
    axis.set_ylim(-0.6, len(names) - 0.35)
    axis.set_xlabel("longest single write during the migration, ms (log scale)", color=muted)
    axis.tick_params(colors=muted, length=0)
    axis.tick_params(axis="y", labelcolor=ink)
    axis.grid(axis="x", which="major", color="#efefef")
    axis.set_axisbelow(True)
    for side in axis.spines.values():
        side.set_visible(False)
    figure.legend(*axis.get_legend_handles_labels(), loc="upper right", frameon=False, ncols=2)
    figure.suptitle(
        f"How long a write waits, {result['rows'] / 1e6:g} million rows",
        x=0.02,
        ha="left",
        color=ink,
    )
    figure.tight_layout()
    figure.savefig(path, metadata={"Date": None})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=5_000_000)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "locks.json")
    parser.add_argument("--svg", type=Path, default=ROOT / "docs" / "locks.svg")
    args = parser.parse_args()

    runs: dict[str, dict[str, list[dict[str, float]]]] = {}
    with PostgresContainer(
        f"postgres:{tools.POSTGRES_MAJOR}", username="migrev", password="migrev"
    ) as container:
        tools.postgres_env(container)
        with connect() as db:
            server = db.info.parameter_status("server_version")
            for name, scenario in SCENARIOS.items():
                runs[name] = {"naive": [], "suggested": []}
                for number in range(args.runs):
                    for variant, found in runs[name].items():
                        create_table(db, args.rows)
                        found.append(measure(db, scenario[variant], args.rows))
                        print(name, variant, number + 1, found[-1], file=sys.stderr)

    result = {
        "date": datetime.datetime.now(datetime.UTC).date().isoformat(),
        "command": "make locks",
        "postgres": server,
        "hardware": f"{platform.system()} {platform.machine()}, {os.cpu_count()} CPUs, "
        "Postgres in Docker with default settings",
        "rows": args.rows,
        "writers": WRITERS,
        "note": "every value is the median of the runs",
        "scenarios": {
            name: {
                "title": SCENARIOS[name]["title"],
                **{
                    variant: {
                        **{k: statistics.median(r[k] for r in found) for k in found[0]},
                        "longest_write_ms_of_each_run": [r["longest_write_ms"] for r in found],
                    }
                    for variant, found in variants.items()
                },
            }
            for name, variants in runs.items()
        },
    }
    args.out.parent.mkdir(exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    chart(result, args.svg)


if __name__ == "__main__":
    main()
