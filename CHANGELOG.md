# Changelog

## 0.1.0 (unreleased)

First version.

- `migrev check`, `collect` and `review` with markdown, JSON and GitHub reports.
- 18 rules about locks, table rewrites, data loss, rolling deploys and data migrations.
- Optional explanations through the Claude API or your own signed-in `claude` program.
- GitHub Action with separate jobs for untrusted code and for secrets.
- Benchmark against django-migration-linter and Squawk, and a measurement of write pauses.
