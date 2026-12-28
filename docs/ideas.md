# Ideas, out of scope for v1

- Rule for `DROP INDEX` without `CONCURRENTLY` (short but exclusive lock).
- Rule for `TRUNCATE`, `VACUUM FULL` and `LOCK TABLE`; today they are reported as `unparsed`.
- Collation changes rebuild indexes without rewriting the table; no rule covers them.
- Dropping `db_default` from an existing required column breaks inserts from the previous release.
- Recognise the second release of a column drop, when Django's state no longer has the field,
  instead of asking for a suppression comment.
