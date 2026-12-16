#!/bin/bash
# Weekly launchd job. OBSCURIBOXD_AUTO_PUSH=0 builds only.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
mkdir -p logs
db=films_complete.db
archive="$db.gz"
browser=../frontend/public/catalogue.json.gz
artifacts=("$archive" "$browser")
auto_push="${OBSCURIBOXD_AUTO_PUSH:-1}"

check_checkout() {
  if [[ "$(git symbolic-ref --short HEAD)" != main ||
        "$(git rev-parse HEAD)" != "$start" ||
        "$(git ls-remote --exit-code origin refs/heads/main | cut -f1)" != "$start" ]] ||
      ! git diff --cached --quiet || [[ -n "$(git ls-files -u)" ]]; then
    echo "Refusing automatic deployment: expected synced main with no staged changes." >&2
    exit 1
  fi
}

exec > >(tee "logs/refresh_$(date +%Y%m%d_%H%M%S).log") 2>&1
{
  echo "===== Obscuriboxd weekly refresh $(date) ====="
  if [[ "$auto_push" == 1 ]]; then
    start=$(git rev-parse HEAD)
    check_checkout
  fi
  git ls-files --error-unmatch -- "${artifacts[@]}" >/dev/null
  git diff --cached --quiet -- "${artifacts[@]}" && git diff --quiet -- "${artifacts[@]}" || {
    echo "Refusing to overwrite unpublished catalogue edits." >&2
    exit 1
  }

  # Generate both artifacts in isolation. A failed export must leave the
  # last good checkout intact so the next scheduled refresh can still run.
  stage=$(mktemp -d "$PWD/logs/refresh.XXXXXXXX")
  trap 'find "$stage" -type f -delete && rmdir "$stage"' EXIT
  if [[ -e "$db-wal" || -e "$db-journal" ]]; then
    echo "Refusing to replace active SQLite database." >&2
    exit 1
  fi
  shasum -a 256 "$db" "${artifacts[@]}" > "$stage/before"
  cp "$db" "$archive" "$stage/"
  DB_PATH="$stage/$db" venv/bin/python refresh_db.py --recent-years 1 --popular-pages 30
  venv/bin/python catalogue_export.py --bundle "$stage/$archive" --output "$stage/catalogue.json.gz"
  if [[ "$auto_push" == 1 ]]; then
    check_checkout
  fi
  if [[ -e "$db-wal" || -e "$db-journal" ]]; then
    echo "Refusing to replace active SQLite database." >&2
    exit 1
  fi
  shasum -a 256 -c "$stage/before"
  mv "$stage/$db" "$db"
  mv "$stage/$archive" "$archive"
  mv "$stage/catalogue.json.gz" "$browser"

  if [[ "$auto_push" == 1 ]] && ! git diff --quiet -- "${artifacts[@]}"; then
    git commit --only -m "chore: weekly database refresh ($(date +%Y-%m-%d))" -- "${artifacts[@]}"
    revision=$(git rev-parse HEAD)
    [[ "$(git rev-parse "$revision^")" == "$start" ]] || exit 1
    git -C .. diff --quiet "$start" "$revision" -- . \
      ":(exclude)backend/$archive" ":(exclude)frontend/public/catalogue.json.gz"
    git push origin "$revision:refs/heads/main"
  fi
  echo "===== Done $(date) ====="
}
