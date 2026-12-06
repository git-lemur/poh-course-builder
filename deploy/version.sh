#!/bin/sh
# Prints the short git SHA of the commit in directory $1 (internal build metadata only; the user-facing
# version is the committed VERSION file). Prints nothing if git metadata is unavailable.
src="${1:-.}"
if [ -n "$GIT_SHA" ]; then
  echo "$GIT_SHA"
elif command -v git >/dev/null 2>&1; then
  git -C "$src" rev-parse --short=7 HEAD 2>/dev/null || true
fi
