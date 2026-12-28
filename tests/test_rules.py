"""Every rule has at least one positive and one negative example."""

import pytest

from migrev.model import Bundle, ColumnChange, Migration, Operation, Severity
from migrev.rules.engine import RULE_IDS, analyze

T = 'ALTER TABLE "shop_order" '


def op(*sql, kind="RunSQL", source="x", columns=()):
    return {"sql": list(sql), "kind": kind, "source": source, "columns": list(columns)}


def migration(*operations, atomic=True, name="0002_a", is_new=True):
    return Migration(
        app="shop",
        name=name,
        path=f"shop/migrations/{name}.py",
        atomic=atomic,
        is_new=is_new,
        operations=[
            Operation(index=i, description="", line=i + 1, **o) for i, o in enumerate(operations)
        ],
    )


def review(*migrations, **options):
    bundle = Bundle(
        schema_version=1,
        base_sha="a",
        head_sha="b",
        django_version="6.1.4",
        migrations=list(migrations),
    )
    return analyze(bundle, **options)


def ids(*operations, atomic=True):
    return [f.rule_id for f in review(migration(*operations, atomic=atomic))]


def column(name, old, new=None, null_checked=False):
    return ColumnChange(
        table="shop_order", column=name, old_type=old, new_type=new, null_checked=null_checked
    )


SQL_CASES = [
    # rule ids, statement
    (["L001"], 'CREATE INDEX "i" ON "shop_order" ("a")'),
    (["L001"], 'CREATE UNIQUE INDEX "i" ON "shop_order" ("a") WHERE "b" > 1'),
    (["L001"], "create index on public.shop_order using gin (a gin_trgm_ops)"),
    (["L002"], 'CREATE INDEX CONCURRENTLY "i" ON "shop_order" ("a")'),
    (["L002"], 'DROP INDEX CONCURRENTLY IF EXISTS "i"'),
    (["L002"], "REINDEX INDEX CONCURRENTLY i"),
    (["L003"], T + 'ADD CONSTRAINT "c" FOREIGN KEY ("a") REFERENCES "b" ("id") DEFERRABLE'),
    (["L003"], T + 'ADD COLUMN "a" int DEFAULT 1 REFERENCES "b" ("id")'),
    ([], T + 'ADD COLUMN "a" int NULL CONSTRAINT "c" REFERENCES "b" ("id")'),
    ([], T + 'ADD CONSTRAINT "c" FOREIGN KEY ("a") REFERENCES "b" ("id") NOT VALID'),
    (["L004"], T + 'ADD CONSTRAINT "c" UNIQUE ("a")'),
    (["L004"], T + 'ADD UNIQUE ("a")'),
    (["L004"], T + 'ADD COLUMN "a" int NULL UNIQUE'),
    (["L004"], T + 'ADD CONSTRAINT "c" EXCLUDE USING gist ("a" WITH =)'),
    ([], T + 'ADD CONSTRAINT "c" UNIQUE USING INDEX "i"'),
    (["L005"], T + 'ADD CONSTRAINT "c" CHECK ("a" > 0)'),
    (["L005"], T + "ADD CHECK (a > 0)"),
    (["L005"], T + 'ADD COLUMN "a" integer NULL CHECK ("a" >= 0)'),
    ([], T + 'ADD CONSTRAINT "c" CHECK ("a" > 0) NOT VALID'),
    (["L005"], T + "ADD CONSTRAINT c CHECK (a > 0) NOT VALID, ADD CONSTRAINT d CHECK (b > 0)"),
    (["L006"], T + 'ALTER COLUMN "a" SET NOT NULL'),
    ([], T + 'ALTER COLUMN "a" DROP NOT NULL'),
    (["R001"], T + 'ALTER COLUMN "a" TYPE bigint USING "a"::bigint'),
    (["R002"], T + 'ADD COLUMN "a" uuid DEFAULT gen_random_uuid() NOT NULL'),
    (["R002"], T + "ADD a bigserial"),
    (["R002"], T + "ADD a int GENERATED ALWAYS AS (b * 2) STORED"),
    (["R002"], T + "ADD a int DEFAULT (my_function() + 1)"),
    ([], T + "ADD a timestamptz DEFAULT now() NOT NULL"),
    ([], T + "ADD a timestamptz DEFAULT STATEMENT_TIMESTAMP() NOT NULL"),
    ([], T + "ADD a jsonb DEFAULT '{}'::jsonb NOT NULL"),
    ([], T + "ADD a varchar(9) DEFAULT 'new' NOT NULL"),
    (["D001"], T + 'DROP COLUMN "a" CASCADE'),
    (["D001"], "DROP TABLE IF EXISTS shop_order"),
    ([], T + 'DROP CONSTRAINT "c"'),
    (["C001"], T + 'RENAME COLUMN "a" TO "b"'),
    (["C001"], T + "RENAME TO shop_purchase"),
    ([], T + 'RENAME CONSTRAINT "a" TO "b"'),
    ([], 'ALTER INDEX "a" RENAME TO "b"'),
    (["C002"], T + 'ADD COLUMN "a" int NOT NULL'),
    ([], T + 'ADD COLUMN "a" int NULL'),
    (["P002"], "UPDATE shop_order SET a = 1 WHERE a IS NULL"),
    ([], "UPDATE shop_order SET a = 1 WHERE id BETWEEN 1 AND 1000"),
    ([], "SET lock_timeout = '5s'"),
    ([], "COMMENT ON TABLE shop_order IS 'a; DROP TABLE shop_order'"),
    (["unparsed"], "DO $$ BEGIN DROP TABLE x; END $$"),
    (["unparsed"], "TRUNCATE shop_order"),
    (["unparsed"], "VACUUM FULL shop_order"),
    (["unparsed"], "ALTER TABLE shop_order ATTACH PARTITION p DEFAULT"),
    (["unparsed"], "this is 'not sql"),
    (["D001", "L006"], T + 'ALTER a SET NOT NULL, DROP COLUMN "b"'),
    (["D001"], "-- cleanup\nDROP TABLE shop_order;"),
]


@pytest.mark.parametrize(("expected", "sql"), SQL_CASES, ids=[s[-60:] for _, s in SQL_CASES])
def test_statement(expected, sql):
    assert sorted(ids(op(sql))) == expected


def test_concurrent_index_is_fine_without_a_transaction():
    sql = 'CREATE INDEX CONCURRENTLY "i" ON "shop_order" ("a")'
    assert ids(op(sql), atomic=False) == []


def test_concurrently_next_to_another_statement_fails_even_without_atomic():
    sql = "SET lock_timeout = '1s'; CREATE INDEX CONCURRENTLY i ON shop_order (a)"
    assert ids(op(sql), atomic=False) == ["L002"]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("varchar(10)", "varchar(20)", []),
        ("varchar(10)", "text", []),
        ("varchar(10)", "varchar", []),
        ("text", "varchar", []),
        ("numeric(10, 2)", "numeric(12, 2)", []),
        ("numeric(10, 2)", "numeric", []),
        ("integer", "integer", []),
        ("integer", "int4", []),
        ("cidr", "inet", []),
        ("integer", "bigint", ["R001"]),
        ("numeric(10, 2)", "numeric(12, 4)", ["R001"]),
        ("timestamp", "timestamp with time zone", ["R001"]),
        ("char(5)", "char(9)", ["R001"]),
        ("text", "jsonb", ["R001"]),
        ("varchar(20)", "varchar(10)", ["D002"]),
        ("text", "varchar(10)", ["D002"]),
        ("numeric(10, 2)", "numeric(10, 4)", ["D002"]),
        ("numeric", "numeric(10, 2)", ["D002"]),
        ("numeric(10, 2)", "integer", ["D002"]),
        ("bigint", "integer", ["D002"]),
        ("double precision", "real", ["D002"]),
        ("timestamp with time zone", "date", ["D002"]),
    ],
)
def test_type_change(old, new, expected):
    sql = T + f'ALTER COLUMN "a" TYPE {new}'
    assert ids(op(sql, kind="AlterField", columns=[column("a", old, new)])) == expected
    assert ids(op(sql, columns=[column("a", old)])) == expected  # RunSQL: new type from SQL


def test_not_null_after_validated_check_in_the_same_pull_request():
    add = op(T + 'ADD CONSTRAINT "c" CHECK ("a" IS NOT NULL) NOT VALID')
    validate = op(T + 'VALIDATE CONSTRAINT "c"')
    not_null = op(T + 'ALTER COLUMN "a" SET NOT NULL')
    split = [migration(o, name=f"000{i}") for i, o in enumerate([add, validate, not_null], 2)]
    assert review(*split) == []
    assert [f.rule_id for f in review(split[0], split[2])] == ["L006"]


@pytest.mark.parametrize(
    ("condition", "proven"),
    [
        ('"a" IS NOT NULL', True),
        ("(a IS NOT NULL)", True),
        ("NOT (a IS NULL)", True),
        ("a IS NULL", False),
        ("NOT (a IS NOT NULL)", False),
        ("a IS NOT NULL OR b > 1", False),
    ],
)
def test_which_checks_prove_not_null(condition, proven):
    check = op(T + f'ADD CONSTRAINT "c" CHECK ({condition})')
    not_null = op(T + 'ALTER COLUMN "a" SET NOT NULL')
    assert ("L006" not in ids(check, not_null)) is proven


def test_check_on_another_column_does_not_prove_not_null():
    add = op(T + 'ADD CONSTRAINT "c" CHECK ("b" IS NOT NULL) NOT VALID')
    validate = op(T + 'VALIDATE CONSTRAINT "c"')
    not_null = op(T + 'ALTER COLUMN "a" SET NOT NULL')
    assert "L006" in ids(add, validate, not_null)


def test_not_null_proven_by_an_earlier_release():
    sql = T + 'ALTER COLUMN "a" SET NOT NULL'
    assert ids(op(sql, columns=[column("a", "text", null_checked=True)])) == []
    assert ids(op(sql, columns=[column("b", "text", null_checked=True)])) == ["L006"]


def test_validating_in_the_same_transaction_defeats_not_valid():
    add = op(T + 'ADD CONSTRAINT "c" CHECK ("a" > 0) NOT VALID')
    validate = op(T + 'VALIDATE CONSTRAINT "c"')
    assert ids(add, validate) == ["L005"]
    assert ids(add, validate, atomic=False) == []


def test_heavy_operations_in_one_transaction():
    index = op('CREATE INDEX "i" ON "shop_order" ("a")')
    check = op(T + 'ADD CONSTRAINT "c" CHECK ("a" > 0)')
    findings = review(migration(index, check))
    assert [f.rule_id for f in findings] == ["L001", "L005", "L007"]
    assert findings[-1].operation_index == 1
    assert ids(index, check, atomic=False) == ["L001", "L005"]
    assert ids(index, op(T + "ADD b int NULL")) == ["L001"]


CREATE = 'CREATE TABLE "shop_order" ("id" bigint)'


def test_table_created_in_the_pull_request_is_exempt():
    index = op('CREATE INDEX "i" ON "shop_order" ("a")', T + 'ALTER "a" TYPE bigint')
    assert ids(op(CREATE), index) == []
    assert review(migration(op(CREATE)), migration(index, name="0003")) == []
    renamed = op(T + "RENAME TO shop_purchase", "CREATE INDEX i ON shop_purchase (a)")
    assert ids(op(CREATE), renamed) == []


def test_exemption_does_not_leak():
    index = op('CREATE INDEX "i" ON "shop_order" ("a")')
    assert ids(op(CREATE), op("CREATE INDEX i ON other (a)")) == ["L001"]
    assert ids(op(CREATE), op("CREATE INDEX i ON audit.shop_order (a)")) == ["L001"]
    assert ids(op("CREATE TABLE IF NOT EXISTS shop_order (id int)"), index) == ["L001"]
    # An edited or squashed migration describes tables production already has.
    edited = migration(op(CREATE), is_new=False)
    assert [f.rule_id for f in review(edited, migration(index, name="0003"))] == ["L001"]


def test_default_dropped_later_in_the_pull_request():
    add = op(T + 'ADD COLUMN "a" int DEFAULT 1 NOT NULL')
    drop = op(T + 'ALTER COLUMN "a" DROP DEFAULT')
    assert ids(add) == []
    assert ids(op(*add["sql"], *drop["sql"])) == ["C002"]
    assert [f.rule_id for f in review(migration(add), migration(drop, name="0003"))] == ["C002"]
    keep = op(T + 'ALTER COLUMN "a" SET DEFAULT 2')
    assert ids(add, drop, keep) == []


def python(body, call="migrations.RunPython(forward, migrations.RunPython.noop)", imports=""):
    source = f"{imports}\ndef forward(apps, schema_editor):\n"
    source += '    Order = apps.get_model("shop", "Order")\n'
    source += "".join(f"    {line}\n" for line in body.splitlines()) + call
    return op(kind="RunPython", source=source)


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        ("migrations.RunPython(forward)", ["P001"]),
        ("migrations.RunPython(code=forward, reverse_code=None)", ["P001"]),
        ("migrations.RunPython(forward, backward)", []),
        ("migrations.RunPython(forward, reverse_code=backward)", []),
        ("migrations.RunPython(*arguments)", []),
        (
            "migrations.SeparateDatabaseAndState([migrations.RunPython(forward)])",
            ["P001"],
        ),
    ],
)
def test_run_python_reverse(call, expected):
    assert ids(python("pass", call)) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('migrations.RunSQL("SELECT 1")', ["S001"]),
        ('migrations.RunSQL("SELECT 1", None)', ["S001"]),
        ('migrations.RunSQL("SELECT 1", reverse_sql=migrations.RunSQL.noop)', []),
        ('migrations.RunSQL("SELECT 1", "SELECT 2")', []),
    ],
)
def test_run_sql_reverse(source, expected):
    assert ids(op("SELECT 1", source=source)) == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("for o in Order.objects.all():\n    o.save()", ["P002"]),
        ("for o in Order.objects.iterator():\n    o.save()", ["P002"]),
        ("for o in Order.objects.filter(a=1):\n    print(o)", ["P002"]),
        ("rows = Order.objects.all()\nfor o in rows:\n    print(o)", ["P002"]),
        ("rows = list(Order.objects.all())", ["P002"]),
        ("x = [o.a for o in Order.objects.all()]", ["P002"]),
        ("Order.objects.update(a=1)", ["P002"]),
        ("Order.objects.filter(a=None).update(a=1)", ["P002"]),
        ("Order.objects.all().delete()", ["P002"]),
        ("for o in Order.objects.iterator():\n    print(o)", []),
        ("Order.objects.filter(pk__in=ids).update(a=1)", []),
        ("Order.objects.filter(pk=1).update(a=1)", []),
        ("ids = list(Order.objects.values_list('pk', flat=True)[:1000])", []),
        ("for o in Order.objects.all()[:100]:\n    o.save()", []),
        ("order = Order.objects.first()\norder.save()", []),
        ("settings = {}\nsettings.update(a=1)", []),
        ("Order.objects.create(a=1)", []),
    ],
)
def test_unbatched_data(body, expected):
    assert ids(python(body)) == expected


def test_unbatched_data_in_helper_and_lambda():
    helper = "def helper(Order):\n    Order.objects.update(a=1)\n"
    assert ids(python("helper(Order)", imports=helper)) == ["P002"]
    code = 'lambda apps, _: apps.get_model("shop", "Order").objects.update(a=1)'
    call = f"migrations.RunPython({code}, migrations.RunPython.noop)"
    assert ids(op(kind="RunPython", source=call)) == ["P002"]


def test_unbatched_reverse_is_not_reported():
    reverse = "def backward(apps, _):\n    apps.get_model('a', 'B').objects.update(a=1)\n"
    call = "migrations.RunPython(forward, backward)"
    assert ids(python("pass", call, imports=reverse)) == []


def test_run_python_with_schema_change():
    add = op(T + "ADD b int NULL")
    assert ids(add, python("pass")) == ["P003"]
    assert ids(add, python("pass"), atomic=False) == []
    assert ids(op(CREATE), python("pass")) == []
    assert ids(op("ANALYZE shop_order"), python("pass")) == []


@pytest.mark.parametrize(
    ("imports", "body", "expected"),
    [
        ("from shop.models import Order", "Order.objects.create()", ["P004"]),
        ("from ..models import Order as O", "O.objects.create()", ["P004"]),
        ("from shop import models", "models.Order.objects.create()", ["P004"]),
        ("import shop.models", "shop.models.Order.objects.create()", ["P004"]),
        ("from shop.models.orders import Order", "Order(a=1).save()", ["P004"]),
        ("from django.contrib.auth import get_user_model", "get_user_model()", ["P004"]),
        ("from django.db import models", "models.Value(1)", []),
        ("from django.db.models import F", "Order.objects.filter(pk=1).update(a=F('b'))", []),
        ("from shop.models import STATUS_NEW", "print(STATUS_NEW)", []),
        ("from shop.services import run", "run()", []),
    ],
)
def test_direct_model_import(imports, body, expected):
    source = python(body, imports=imports)["source"]
    if "Order" in imports:
        source = source.replace('    Order = apps.get_model("shop", "Order")\n', "")
    assert ids(op(kind="RunPython", source=source)) == expected


INDEX = 'CREATE INDEX "i" ON "shop_order" ("a")'


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("# migrev: ignore[L001] reason=tiny table\nAddIndex()", "tiny table"),
        ("AddIndex()  # migrev: ignore[S001, L001] reason=tiny", "tiny"),
        ("# migrev: ignore[L001]\nAddIndex()", None),
        ("# migrev: ignore[L001] reason=\nAddIndex()", None),
        ("# migrev: ignore[L003] reason=other rule\nAddIndex()", None),
        ('AddIndex("# migrev: ignore[L001] reason=in a string")', None),
        ("class Migration:\n    # migrev: ignore[L001] reason=not tied\n    x = 1", None),
    ],
)
def test_suppression(source, reason):
    (finding,) = review(migration(op(INDEX, source=source)))
    assert finding.suppressed == reason


def test_finding_details_and_options():
    m = migration(op(INDEX))
    (finding,) = review(m, postgres_version=16)
    assert finding.severity is Severity.BLOCK
    assert (finding.migration, finding.path, finding.line) == ("shop.0002_a", m.path, 1)
    assert finding.docs == "https://www.postgresql.org/docs/16/sql-createindex.html"
    assert finding.lock == "SHARE"
    assert review(m, disable={"L001"}) == []


def test_every_rule_in_the_spec_is_registered():
    assert RULE_IDS == sorted(
        "L001 L002 L003 L004 L005 L006 L007 R001 R002 D001 D002 "
        "C001 C002 P001 P002 P003 P004 S001".split()
    )
