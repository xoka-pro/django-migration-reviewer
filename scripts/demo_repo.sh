#!/usr/bin/env bash
# Turns demo/ into a repository whose last commit adds migrations 0002 and later.
set -euo pipefail
source="$(cd "$(dirname "$0")/../demo" && pwd)"
target="$1"
commit() {
  git -C "$target" add -A
  git -C "$target" -c user.name=demo -c user.email=demo@example.com -c commit.gpgsign=false \
    commit -qm "$1"
}
mkdir -p "$target"
git -C "$target" init -q -b main
cp -R "$source/." "$target/"
rm "$target"/shop/migrations/000[2-9]_*.py
commit "base"
cp "$source"/shop/migrations/000[2-9]_*.py "$target/shop/migrations/"
commit "add migrations"
