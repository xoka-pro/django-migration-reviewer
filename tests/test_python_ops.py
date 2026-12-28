import ast

from migrev.collect.python_ops import split_operations

TEXT = """\
from django.db import migrations
from shop.models import Order


def helper(order):
    order.save()


def forward(apps, schema_editor):
    helper(Order.objects.first())


def unrelated():
    pass


class Migration(migrations.Migration):
    operations = [
        # migrev: ignore[P001] reason=one-off
        migrations.RunPython(forward),
        migrations.RunSQL("SELECT 1"),  # migrev: note
    ]
"""


def test_run_python_fragment_carries_functions_imports_and_comment():
    fragment = split_operations(TEXT, 2)[0]
    assert fragment.line == 20
    assert "from shop.models import Order" in fragment.source
    assert "def forward" in fragment.source
    assert "def helper" in fragment.source
    assert "unrelated" not in fragment.source
    assert "ignore[P001]" in fragment.source


def test_plain_operation_fragment_is_only_the_call():
    fragment = split_operations(TEXT, 2)[1]
    assert fragment.line == 21
    assert fragment.source == 'migrations.RunSQL("SELECT 1")  # migrev: note'


def test_dynamic_operations_fall_back_to_whole_file():
    text = "class Migration:\n    operations = [make(n) for n in range(2)]\n"
    fragments = split_operations(text, 2)
    assert [f.source for f in fragments] == [text, text]
    assert fragments[0].line == 2


def test_missing_operations_list_falls_back_to_whole_file():
    text = "class Migration(Base):\n    pass\n"
    assert split_operations(text, 1)[0].source == text


def test_annotated_operations_are_found():
    text = "class Migration:\n    operations: list = [\n        A(),\n    ]\n"
    assert split_operations(text, 1)[0].line == 3


def test_every_fragment_parses_on_its_own():
    for fragment in split_operations(TEXT, 2):
        ast.parse(fragment.source)
