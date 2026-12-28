"""The benchmark must notice generated code that does not run."""

import pytest

from bench.advice import try_advice
from bench.project import load_cases
from migrev.advise.schema import CheckedAdvice, MigrationStep, Usage

pytestmark = pytest.mark.integration
CASES = {c.id: c for c in load_cases() if not c.holdout}
HEAD = "from django.db import migrations, models\n\nclass Migration(migrations.Migration):\n"


def advice(*codes, rejected=None):
    return CheckedAdvice(
        summary="s",
        steps=[MigrationStep(name="n", code=code, when="w") for code in codes],
        steps_rejected=rejected,
        additional_notes=[],
        model="m",
        prompt_version="p",
        usage=Usage(input_tokens=0, output_tokens=0, cost_usd=0, latency_s=0),
    )


def outcome(tmp_path, *codes, **kwargs):
    return try_advice(CASES["set-not-null"], advice(*codes, **kwargs), tmp_path)


def test_steps_run_in_order(tmp_path):
    first = (
        HEAD + '    operations = [migrations.AddField("order", "x", models.TextField(null=True))]'
    )
    second = HEAD + '    operations = [migrations.RemoveField("order", "x")]'
    model = "from django.db import models\n\nclass Order(models.Model):\n    pass"
    assert outcome(tmp_path, first, model, "", second) == ("ran", "")


def test_loops_see_rows(tmp_path):
    loop = (
        "from django.db import migrations\n\n"
        "def fill(apps, schema_editor):\n"
        '    for order in apps.get_model("shop", "Order").objects.all():\n'
        "        order.no_such_method()\n\n"
        "class Migration(migrations.Migration):\n"
        "    operations = [migrations.RunPython(fill)]"
    )
    result, detail = outcome(tmp_path, loop)
    assert result == "failed"
    assert "no_such_method" in detail


@pytest.mark.parametrize(
    ("codes", "expected"),
    [
        ([HEAD + '    operations = [migrations.RunSQL("ALTER TABLE nope ADD x int")]'], "failed"),
        (['migrations.RemoveField("order", "x")'], "failed"),
        (["class Order:\n    pass"], "no_migration"),
        ([], "no_migration"),
    ],
)
def test_other_outcomes(tmp_path, codes, expected):
    assert outcome(tmp_path, *codes)[0] == expected


def test_rejected_code_is_never_run(tmp_path):
    assert outcome(tmp_path, rejected="it imports os") == ("rejected", "it imports os")


@pytest.mark.parametrize("case", CASES.values(), ids=lambda c: c.id)
def test_every_open_case_can_be_filled(case, tmp_path):
    step = HEAD + '    operations = [migrations.RunSQL("SELECT 1")]'
    assert try_advice(case, advice(step), tmp_path) == ("ran", "")
