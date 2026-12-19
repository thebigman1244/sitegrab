#!/usr/bin/env bash
# Create the GitHub repository for this project and push to it.
set -euo pipefail

name="${1:-sitegrab}"
visibility="${2:-public}"
description="Save a complete, offline copy of any web page or site from the terminal."

if ! command -v gh >/dev/null; then
  echo "gh is required: https://cli.github.com" >&2
  exit 1
fi
if ! gh auth status >/dev/null 2>&1; then
  echo "run: gh auth login" >&2
  exit 1
fi

root="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$root" ]; then
  root="$(cd "$(dirname "$0")/.." && pwd)"
  git -C "$root" init -b main
fi
cd "$root"

if ! git config user.email >/dev/null; then
  echo "set a git identity first:" >&2
  echo '  git config --global user.name "Your Name"' >&2
  echo '  git config --global user.email "you@example.com"' >&2
  exit 1
fi

if git remote get-url origin >/dev/null 2>&1; then
  remote="$(git remote get-url origin)"
  echo "origin already set: $remote"
else
  owner="$(gh api user --jq .login)"
  case "$visibility" in
    public|private|internal) ;;
    *) echo "visibility must be public, private or internal" >&2; exit 1 ;;
  esac
  gh repo create "$owner/$name" "--$visibility" --description "$description" --source . --remote origin
  gh repo edit --add-topic web-archiver --add-topic website-downloader --add-topic warc --add-topic playwright --add-topic offline
fi

git add -A
if ! git diff --cached --quiet; then
  git commit -m "${3:-Initial commit}"
fi
git branch -M main
git push -u origin main

gh repo view --web >/dev/null 2>&1 || true
echo "published: $(git remote get-url origin)"
