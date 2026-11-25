#!/usr/bin/env bash
#
# Secret scan over everything git actually tracks.
#
# Why this exists: a manual one-off scan is how false confidence happens. I ran
# one before publishing that looked for Google keys as `AIza…`, which was the
# format until 2026-05-28. New AI Studio keys are auth keys that look like
# `AQ.Ab…` (53 chars), so that scan would have waved a real key straight through.
# A pattern that lives only in a terminal history repeats the mistake; one that
# lives in the repo gets corrected once.
#
# It prints file names, never the matched value: a secret printed into CI logs is
# a secret disclosed.
#
# Usage:  ./scripts/scan-secrets.sh
# Exit:   0 clean · 1 findings · 2 not a git repository

set -uo pipefail

if ! git rev-parse --show-toplevel >/dev/null 2>&1; then
    echo "not a git repository" >&2
    exit 2
fi
cd "$(git rev-parse --show-toplevel)" || exit 2

# name|extended-regex
PATTERNS=(
    "google-auth-key|AQ\.Ab[0-9A-Za-z_.-]{10,}"
    "google-legacy-key|AIza[0-9A-Za-z_-]{35}"
    "anthropic-key|sk-ant-[0-9A-Za-z_-]{20,}"
    "openai-style-key|sk-[0-9A-Za-z]{32,}"
    "github-token|gh[pousr]_[0-9A-Za-z]{20,}"
    "github-pat|github_pat_[0-9A-Za-z_]{20,}"
    "gitlab-token|glpat-[0-9A-Za-z_-]{20,}"
    "aws-access-key-id|AKIA[0-9A-Z]{16}"
    "slack-token|xox[baprs]-[0-9A-Za-z-]{10,}"
    "private-key-block|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)

echo "scanning tracked files…"
found=0
for entry in "${PATTERNS[@]}"; do
    name="${entry%%|*}"
    regex="${entry#*|}"
    # -l: files only. The value never reaches this shell's output.
    hits=$(git grep -lIE "$regex" -- . 2>/dev/null || true)
    if [ -n "$hits" ]; then
        found=1
        echo "  !! $name"
        while IFS= read -r file; do
            echo "       $file"
        done <<< "$hits"
    fi
done

if [ "$found" -eq 0 ]; then
    echo "clean: no key-shaped strings in tracked files"
    echo
    echo "note: OpenWeather keys are 32 hex characters and are NOT matched here,"
    echo "      because that shape collides with hashes. Keep them in .env, which"
    echo "      .gitignore already excludes."
    exit 0
fi

echo
echo "FOUND potential secrets in tracked files. Rotate the key, then remove it"
echo "from history before publishing. Do not simply delete the line in a new commit:"
echo "the value stays in the log."
exit 1
