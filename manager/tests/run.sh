#!/bin/bash
# End-to-end test of the manager. It never touches this repository, the real archive or your
# settings: everything happens in a throwaway clone with its own origin, archive and config.
#   manager/tests/run.sh
# Needs the project's .venv and the site's node_modules (for Playwright). PW_CHANNEL=chrome uses
# an installed Chrome instead of Playwright's own Chromium.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$REPO/.venv/bin/python"
WORK="$(mktemp -d)"
SERVER_PID=""
cleanup() { [ -n "$SERVER_PID" ] && kill "$SERVER_PID" 2>/dev/null || true; rm -rf "$WORK"; }
trap cleanup EXIT

"$PY" "$REPO/manager/tests/test_screening.py" | tail -1          # the rejection rules, directly
"$PY" "$REPO/manager/tests/test_discovery.py" | tail -1          # literature screening: tables and workbook
"$PY" "$REPO/manager/tests/test_rowids.py" | tail -1            # permanent row ids
"$PY" "$REPO/manager/tests/test_rules.py" | tail -1              # the rules that read cells, units and conversions
"$PY" "$REPO/manager/tests/test_skills.py" | tail -1             # the manager's copy of the literature skills
"$PY" "$REPO/manager/tests/test_guard.py" | tail -1              # the guard in front of the archive tool
"$PY" "$REPO/manager/tests/test_autocontinue.py" | tail -1       # when the manager continues a run by itself
"$PY" "$REPO/manager/tests/test_archive_runs.py" | tail -1       # which archive runs are listed as unfinished
"$PY" "$REPO/manager/tests/test_models.py" | tail -1            # the Claude model ids read from Claude Code
"$PY" "$REPO/manager/tests/test_refetch.py" | tail -1           # trying the missing full texts of a run again
"$PY" "$REPO/manager/tests/test_newrows.py" | tail -1           # what a repeated search adds, and continuing at once
"$PY" "$REPO/manager/tests/test_search_gate.py" | tail -1       # one pace towards PubMed and Crossref for all sessions
"$PY" "$REPO/manager/tests/test_parallel.py" | tail -1          # ten research sessions at the same time

git clone -q --bare "$REPO" "$WORK/origin.git"
git clone -q "$WORK/origin.git" "$WORK/repo"
cd "$WORK/repo"
git config user.name "Manager Test"; git config user.email "test@example.invalid"
# test the working tree as it is now, committed or not
rsync -a --delete "$REPO/manager/" manager/ && rsync -a "$REPO/scripts/" scripts/ --exclude __pycache__
git add -A >/dev/null 2>&1; git commit -q -m "state under test" >/dev/null 2>&1 || true; git push -q >/dev/null 2>&1 || true
CLED_REQUIRE_PARQUET=1 CLED_DISTRIBUTION=1 "$PY" scripts/build_all.py >/dev/null
# if a generator changed since the documents were last built, the rebuild changes them: start clean
git add -A >/dev/null 2>&1; git commit -q -m "rebuilt documents" >/dev/null 2>&1 || true; git push -q >/dev/null 2>&1 || true

"$PY" "$REPO/manager/tests/make_archive.py" "$WORK/repo" "$WORK/archive"
mkdir -p "$WORK/config" && echo "{\"archive\": \"$WORK/archive\"}" > "$WORK/config/config.json"

start_server() {   # $1 = extra environment assignment or empty; sets SERVER_PID and URL
  if [ -n "$SERVER_PID" ]; then kill "$SERVER_PID" 2>/dev/null || true; wait "$SERVER_PID" 2>/dev/null || true; fi
  : > "$WORK/server.log"
  env MANAGER_CONFIG_DIR="$WORK/config" MANAGER_CLAUDE="$REPO/manager/tests/fake_claude.py" \
      MANAGER_DISCOVERY_SKILL="$REPO/manager/tests/fake_skill" MANAGER_DOWNLOADS="$WORK/downloads" MANAGER_TRASH="$WORK/trash" MANAGER_NO_REVEAL=1 MANAGER_TEST_SIGNED_OUT="$WORK/signed_out" ${1:-X=1} "$PY" -u manager/server.py > "$WORK/server.log" 2>&1 &
  SERVER_PID=$!
  for _ in $(seq 50); do grep -q "^URL " "$WORK/server.log" && break; sleep 0.2; done
  URL="$(sed -n 's/^URL //p' "$WORK/server.log")"
  [ -n "$URL" ] || { echo "the manager back end did not start:"; cat "$WORK/server.log"; exit 1; }
}
start_server ""
export MANAGER_TEST_ARCHIVE="$WORK/archive" MANAGER_TEST_SIGNED_OUT="$WORK/signed_out" MANAGER_TEST_URL="$URL" MANAGER_TEST_REPO="$WORK/repo" MANAGER_TEST_ORIGIN="$WORK/origin.git"
export MANAGER_TEST_DOWNLOADS="$WORK/downloads" MANAGER_TEST_TRASH="$WORK/trash" MANAGER_TEST_CONFIG="$WORK/config"
cd "$REPO/site" && node "$REPO/manager/tests/e2e.mjs" main
# second pass: the build is forced to fail, and every change must be undone
cd "$WORK/repo"; start_server "MANAGER_TEST_FAIL_BUILD=1"
export MANAGER_TEST_URL="$URL"
cd "$REPO/site" && node "$REPO/manager/tests/e2e.mjs" rollback
# third part: failures half-way (commit failure, change between plan and apply, kill, quit)
kill "$SERVER_PID" 2>/dev/null || true; wait "$SERVER_PID" 2>/dev/null || true; SERVER_PID=""
cd "$WORK/repo"; git reset -q --hard HEAD; git clean -qfd
"$PY" "$REPO/manager/tests/test_recovery.py" "$WORK/repo" "$WORK/config" | tail -1
echo "manager tests: all passed"
