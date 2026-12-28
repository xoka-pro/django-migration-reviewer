from migrev.model import Bundle, ColumnChange, Migration, Operation


def op(*sql, kind="RunSQL", source="x", columns=()):
    return {"sql": list(sql), "kind": kind, "source": source, "columns": list(columns)}


def migration(*operations, atomic=True, name="0002_a", is_new=True, error=None, path=None):
    return Migration(
        app="shop",
        name=name,
        path=path or f"shop/migrations/{name}.py",
        atomic=atomic,
        is_new=is_new,
        collect_error=error,
        operations=[
            Operation(index=i, description="", line=i + 1, **o) for i, o in enumerate(operations)
        ],
    )


def bundle(*migrations):
    return Bundle(
        schema_version=1,
        base_sha="a" * 40,
        head_sha="b" * 40,
        django_version="6.1.4",
        migrations=list(migrations),
    )


def column(name, old, new=None, null_checked=False):
    return ColumnChange(
        table="shop_order", column=name, old_type=old, new_type=new, null_checked=null_checked
    )
