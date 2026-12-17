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
  local expected="$1"
  if [[ "$(git symbolic-ref --short HEAD)" != main ||
        "$(git rev-parse HEAD)" != "$expected" ||
        "$(git remote get-url --push --all origin | shasum -a 256 | cut -d' ' -f1)" != "$origin_hash" ]] ||
      ! git diff --cached --quiet || [[ -n "$(git ls-files -u)" ]]; then
    echo "Refusing automatic deployment: expected unchanged main, origin and index." >&2
    exit 1
  fi
}

check_revision() {
  local parent="$1" revision="$2"
  # Require exactly one parent and an artifact-only diff. A timestamp change
  # in the database need not change the browser's public data.
  [[ "$(git rev-list --parents -n 1 "$revision")" == "$revision $parent" ]] || exit 1
  git -C .. diff --quiet "$parent" "$revision" -- . \
    ":(exclude)backend/$archive" ":(exclude)frontend/public/catalogue.json.gz"
}

retry_transport() {
  local attempt="$1" message="$2"
  printf '%s\n' "$message" >&2
  if (( attempt >= 2 )); then return 1; fi
  # Only retry recognized connectivity failures. Authentication, hook failures,
  # non-fast-forward rejections and unknown errors require manual attention.
  case "$message" in
    *"rejected"*|*"hook declined"*|*"Authentication failed"*|*"Permission denied"*|*"could not read Username"*)
      return 1 ;;
    *"Could not resolve host:"*|*"Could not resolve hostname "*|*"Failed to connect to "*|\
    *"Connection reset by peer"*|*"Connection timed out"*|*"Network is unreachable"*|\
    *"Operation timed out"*|*"Temporary failure in name resolution"*)
      echo "Git transport failed. Retrying in $(( 2 << attempt )) seconds." >&2
      sleep "$(( 2 << attempt ))" ;;
    *) return 1 ;;
  esac
}

remote_main() {
  local attempt=0 output
  while true; do
    check_checkout "${1:-$start}"
    if output=$(LC_ALL=C git ls-remote --exit-code origin refs/heads/main 2>&1); then
      printf '%s\n' "$output" | awk '$2 == "refs/heads/main" {print $1}'
      return
    fi
    retry_transport "$attempt" "$output" || return 1
    attempt=$((attempt + 1))
  done
}

publish_pending() {
  local parent revision expected_origin
  read -r parent revision expected_origin < "$pending"
  if [[ "$expected_origin" != "$origin_hash" || "$revision" != "$(git rev-parse HEAD)" ||
        ! "$parent" =~ ^[0-9a-f]{40,64}$ ]]; then
    echo "Pending refresh does not match this checkout. Review before publishing." >&2
    exit 1
  fi
  local attempt=0 output
  while true; do
    [[ "$(cat "$pending")" == "$parent $revision $expected_origin" ]] || exit 1
    check_checkout "$revision"
    check_revision "$parent" "$revision"
    git diff --quiet -- "${artifacts[@]}"
    if [[ "$remote" == "$revision" ]]; then
      break
    elif [[ "$remote" != "$parent" ]]; then
      echo "Pending refresh conflicts with upstream main. Review before publishing." >&2
      exit 1
    fi
    if output=$(LC_ALL=C git push origin "$revision:refs/heads/main" 2>&1); then
      printf '%s\n' "$output"
      break
    fi
    retry_transport "$attempt" "$output" || exit 1
    attempt=$((attempt + 1))
    remote=$(remote_main "$revision")
  done
  # A previous push may have succeeded despite the client losing its response.
  unlink "$pending"
}

exec > >(tee "logs/refresh_$(date +%Y%m%d_%H%M%S).log") 2>&1
{
  echo "===== Obscuriboxd weekly refresh $(date) ====="
  if [[ "$auto_push" == 1 ]]; then
    start=$(git rev-parse HEAD)
    pending=$(git rev-parse --git-path obscuriboxd-weekly.pending)
    origin_hash=$(git remote get-url --push --all origin | shasum -a 256 | cut -d' ' -f1)
    remote=$(remote_main)
    check_checkout "$start"
    if [[ -f "$pending" ]]; then
      publish_pending
    elif [[ "$remote" != "$start" ]]; then
      echo "Refusing automatic deployment: main is not synced." >&2
      exit 1
    fi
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
    remote=$(remote_main)
    check_checkout "$start"
    [[ "$remote" == "$start" ]] || exit 1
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
    check_revision "$start" "$revision"
    # Keep the exact generated commit in a private, per-checkout file. It
    # survives a rejected push without authorizing arbitrary local commits.
    printf '%s %s %s\n' "$start" "$revision" "$origin_hash" > "$pending.tmp"
    mv "$pending.tmp" "$pending"
    publish_pending
  fi
  echo "===== Done $(date) ====="
}
