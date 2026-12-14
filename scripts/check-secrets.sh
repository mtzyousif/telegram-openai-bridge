#!/usr/bin/env bash
# Refuse to commit a .env, a session file, or something that looks like a real
# api_hash pasted into source.  Run manually or from a pre-commit hook.
set -euo pipefail
status=0
while IFS= read -r -d '' file; do
  case "$file" in
    # Docs and examples use obvious placeholder values, and the test suite
    # deliberately uses a fake 32-hex string to exercise validation.
    *.example|*.md|tests/*) continue ;;
  esac
  if grep -nEq '[0-9a-f]{32}' "$file"; then
    echo "possible api_hash or secret in $file" >&2
    status=1
  fi
done < <(git ls-files -z)
if git ls-files --error-unmatch .env >/dev/null 2>&1; then
  echo ".env is tracked by git - remove it: git rm --cached .env" >&2
  status=1
fi
if git ls-files | grep -Eq '\.session$'; then
  echo "a Telegram .session file is tracked by git - remove it" >&2
  status=1
fi
exit "$status"
