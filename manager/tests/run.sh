#!/bin/bash
# End-to-end test of the manager. It never touches this repository, the real archive or your
# settings: everything happens in a throwaway clone with its own origin, archive and config.
#   manager/tests/run.sh
# The parts do not need each other and run at the same time, each in a clone of its own.
# Needs the project's .venv and the site's node_modules (for Playwright). PW_CHANNEL=chrome uses
# an installed Chrome instead of Playwright's own Chromium.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
PY="$REPO/.venv/bin/python"
WORK="$(mktemp -d)"
cleanup() { for f in "$WORK"/*/server.pid; do [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null || true; done; rm -rf "$WORK"; }
trap cleanup EXIT

ONLY="${1:-unit data lists sessions discovery rollback recovery}"      # e.g. run.sh "lists sessions"
# --- the unit tests, six at a time (each says in its first lines what it checks)
unit() { "$PY" "$REPO/manager/tests/test_$1.py" > "$WORK/unit_$1.txt" 2>&1 && tail -1 "$WORK/unit_$1.txt" || { echo "test_$1.py FAILED"; tail -20 "$WORK/unit_$1.txt"; return 1; }; }
export -f unit; export PY REPO WORK
LIST=""
case " $ONLY " in *" unit "*)
  printf '%s\n' screening discovery rowids rules skills guard autocontinue archive_runs models refetch newrows search_gate search_tools parallel safety |
    xargs -P 6 -I{} bash -c 'unit {}' > "$WORK/unit.txt" 2>&1 & LIST="unit:$!" ;;
esac

# --- one clone with the data built, copied for each part
git clone -q --bare "$REPO" "$WORK/origin.git"
# the copy is published as "main", whatever branch is being worked on
git --git-dir "$WORK/origin.git" update-ref refs/heads/main "$(git -C "$REPO" rev-parse HEAD)"
git --git-dir "$WORK/origin.git" symbolic-ref HEAD refs/heads/main
git clone -q "$WORK/origin.git" "$WORK/repo"
cd "$WORK/repo"
git config user.name "Manager Test"; git config user.email "test@example.invalid"
# test the working tree as it is now, committed or not
rsync -a --delete "$REPO/manager/" manager/ && rsync -a "$REPO/scripts/" scripts/ --exclude __pycache__
git add -A >/dev/null 2>&1; git commit -q -m "state under test" >/dev/null 2>&1 || true; git push -q >/dev/null 2>&1 || true
CLED_REQUIRE_PARQUET=1 CLED_DISTRIBUTION=1 "$PY" scripts/build_all.py >/dev/null
# if a generator changed since the documents were last built, the rebuild changes them: start clean
git add -A >/dev/null 2>&1; git commit -q -m "rebuilt documents" >/dev/null 2>&1 || true; git push -q >/dev/null 2>&1 || true

part() {   # $1 = name of the part, $2 = extra environment assignment for the back end
  local name="$1" D="$WORK/$1" URL=""
  mkdir -p "$D/config"
  cp -R "$WORK/origin.git" "$D/origin.git"; cp -R "$WORK/repo" "$D/repo"
  git -C "$D/repo" remote set-url origin "$D/origin.git"
  "$PY" "$REPO/manager/tests/make_archive.py" "$D/repo" "$D/archive" >/dev/null
  echo "{\"archive\": \"$D/archive\"}" > "$D/config/config.json"
  cd "$D/repo"
  if [ "$name" = recovery ]; then "$PY" "$REPO/manager/tests/test_recovery.py" "$D/repo" "$D/config" | tail -1; return "${PIPESTATUS[0]}"; fi
  env MANAGER_CONFIG_DIR="$D/config" MANAGER_CLAUDE="$REPO/manager/tests/fake_claude.py" \
      MANAGER_DISCOVERY_SKILL="$REPO/manager/tests/fake_skill" MANAGER_DOWNLOADS="$D/downloads" MANAGER_TRASH="$D/trash" MANAGER_NO_REVEAL=1 MANAGER_TEST_SIGNED_OUT="$D/signed_out" ${2:-X=1} "$PY" -u manager/server.py > "$D/server.log" 2>&1 &
  echo $! > "$D/server.pid"
  for _ in $(seq 50); do grep -q "^URL " "$D/server.log" && break; sleep 0.2; done
  URL="$(sed -n 's/^URL //p' "$D/server.log")"
  [ -n "$URL" ] || { echo "the manager back end did not start:"; cat "$D/server.log"; return 1; }
  cd "$REPO/site"
  MANAGER_TEST_ARCHIVE="$D/archive" MANAGER_TEST_SIGNED_OUT="$D/signed_out" MANAGER_TEST_URL="$URL" MANAGER_TEST_REPO="$D/repo" MANAGER_TEST_ORIGIN="$D/origin.git" \
    MANAGER_TEST_DOWNLOADS="$D/downloads" MANAGER_TEST_TRASH="$D/trash" MANAGER_TEST_CONFIG="$D/config" node "$REPO/manager/tests/e2e.mjs" "$name"
}
# data, lists, sessions, discovery: see e2e.mjs. rollback: every build is forced to fail and every
# change must be undone. recovery: failures half-way.
FAILED=0
for name in $ONLY; do
  [ "$name" = unit ] && continue
  extra=""; [ "$name" = rollback ] && extra="MANAGER_TEST_FAIL_BUILD=1"
  ( part "$name" "$extra" ) > "$WORK/$name.txt" 2>&1 & LIST="$LIST $name:$!"
done
for x in $LIST; do
  if wait "${x#*:}"; then echo "== ${x%%:*}"; cat "$WORK/${x%%:*}.txt"; else FAILED=1; echo "== ${x%%:*} FAILED"; cat "$WORK/${x%%:*}.txt"; tail -5 "$WORK/${x%%:*}/server.log" 2>/dev/null || true; fi
done
[ "$FAILED" = 0 ] || { echo "manager tests: FAILED"; exit 1; }
echo "manager tests: all passed"
