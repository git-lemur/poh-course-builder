#!/bin/sh
# Prints the build version: $APP_VERSION if set, else YYYY.MM.DD-<7-char SHA> from the git commit
# in directory $1 (commit date in UTC; works with shallow depth-1 checkouts), else "dev".
src="${1:-.}"
if [ -n "$APP_VERSION" ]; then
  echo "$APP_VERSION"
elif command -v git >/dev/null 2>&1 && sha="$(git -C "$src" rev-parse --short=7 HEAD 2>/dev/null)" \
     && day="$(TZ=UTC git -C "$src" log -1 --date=format-local:%Y.%m.%d --format=%cd 2>/dev/null)" && [ -n "$day" ]; then
  echo "$day-$sha"
else
  echo "dev"
fi
