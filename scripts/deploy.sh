#!/usr/bin/env bash
#
# The one deploy path for chessguru.ai. Run ON THE SERVER from the repo root.
#
#   ./scripts/deploy.sh              # backend + frontend
#   ./scripts/deploy.sh backend      # backend only
#   ./scripts/deploy.sh frontend     # frontend only
#
# WHY THIS EXISTS
#
# Three separate deploys in one day reported success while shipping the wrong
# thing, each in a different way:
#
#   1. the backend image build failed on a missing gcc; the script carried on,
#      published the frontend, and left the backend running the OLD image while
#      every log line said the deploy had worked
#   2. `docker compose run frontend-builder` was called without `--build`, so a
#      stale builder image re-emitted a byte-identical bundle and the new code
#      never reached users
#   3. `git pull` failed on a GitHub connection timeout; the rebuild ran on
#      stale code and still exited 0
#
# All three were caught by hand afterwards. None would have been caught by the
# script. So this script asserts, at every stage, that the thing it intended to
# happen actually happened -- and stops on the first failure.
set -euo pipefail

TARGET="${1:-all}"
BRANCH="${DEPLOY_BRANCH:-working-code}"
DOCROOT="${DEPLOY_DOCROOT:-/var/www/chessguru.ai}"
HEALTH_URL="${DEPLOY_HEALTH_URL:-https://chessguru.ai/api/health}"
VERIFY_BASE_URL="${DEPLOY_VERIFY_BASE_URL:-https://chessguru.ai}"

step()  { printf '\n=== %s\n' "$1"; }
ok()    { printf '    OK   %s\n' "$1"; }
die()   { printf '    FAIL %s\n' "$1" >&2; exit 1; }

# --- 0. one deploy at a time ------------------------------------------------
#
# There was no guard here until 2026-10-20. Concurrent runs do not merely
# duplicate work, they interleave: both pull, both `docker compose build` to
# the SAME image tag, both restart. So session A can build B's newer commit
# while reporting A's, and A's strict verification can pass against B's code.
# The assertion in step 2 that HEAD equals origin cannot catch it, because
# both runs pass it independently.
#
# Correcting my own first version of this comment, which claimed three
# sessions had overlapped that morning: they had not. I was guarding by hand
# with `pgrep -f "deploy.sh"` from an ssh command whose own command line
# contains that string, so the check matched ITSELF every time -- three
# "another deploy is running" aborts and a fifteen-minute wait for a process
# that was the waiter. `docker compose build` was never running. The lock is
# still worth having, because the absence of a guard is real, but the urgency
# I attached to it was an artifact of a broken check. Match on something the
# checker cannot contain, or hold a lock like this one and stop guessing.
#
# It fails rather than queues. A second deploy usually wants a commit the
# first one already pulled, so waiting would rebuild for nothing, and a
# command that silently blocks for ten minutes is worse than one that says no.
# And it exits NON-ZERO: an abort that exits 0 reads exactly like a successful
# deploy to anything checking the status, which is the failure mode that let a
# version bump look deployed while the regen supervisor was dead.
DEPLOY_LOCK="${DEPLOY_LOCK:-/var/lock/chessguru-deploy.lock}"
if command -v flock >/dev/null 2>&1; then
  # APPEND, not truncate. `9>` empties the file on open, so the refusing
  # process wiped the holder line before reading it and the diagnostic was
  # always blank -- a message that looks informative and never is. fd 9 only
  # ever carries the lock; the holder line is written through a separate
  # redirect once the lock is actually held.
  exec 9>>"$DEPLOY_LOCK" || die "cannot open deploy lock $DEPLOY_LOCK"
  if ! flock -n 9; then
    printf '    FAIL another deploy holds %s\n' "$DEPLOY_LOCK" >&2
    printf '         holder: %s\n' \
      "$(head -1 "$DEPLOY_LOCK" 2>/dev/null)" >&2
    printf '         NOTHING was deployed. Wait for it to finish, then re-run.\n' >&2
    exit 1
  fi
  printf 'pid %s started %s by %s\n' "$$" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \
    "${SUDO_USER:-${USER:-unknown}}" > "$DEPLOY_LOCK"
  ok "deploy lock held ($DEPLOY_LOCK)"
else
  printf '    note  flock unavailable; deploys are NOT serialised here\n'
fi

# --- 1. working tree must be clean, or a pull will silently not apply -------
step "pre-flight"
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  git status --short | head -10
  die "uncommitted tracked changes on the server; refusing to deploy over them"
fi
ok "worktree clean"

BEFORE_HEAD="$(git rev-parse HEAD)"

# --- 2. pull, and PROVE it moved -------------------------------------------
step "pull $BRANCH"
git fetch origin --quiet || die "git fetch failed (network?); nothing was deployed"
REMOTE_HEAD="$(git rev-parse "origin/$BRANCH")"
git merge --ff-only "origin/$BRANCH" >/dev/null || die "fast-forward failed; server has diverged from $BRANCH"

HEAD_SHA="$(git rev-parse HEAD)"
[ "$HEAD_SHA" = "$REMOTE_HEAD" ] || die "HEAD ($HEAD_SHA) != origin/$BRANCH ($REMOTE_HEAD) after pull"
ok "at $(git log -1 --format='%h %s' | cut -c1-64)"
[ "$HEAD_SHA" = "$BEFORE_HEAD" ] && printf '    note  already at this commit; rebuilding anyway\n'

export GIT_COMMIT="$HEAD_SHA"

# --- 3. backend: build and run must BOTH succeed ---------------------------
if [ "$TARGET" = "all" ] || [ "$TARGET" = "backend" ]; then
  step "backend image"
  docker compose build backend analysis-worker analysis-express \
    || die "backend image build failed; backend still on the previous image"
  ok "image built"

  # Analysis workers scale horizontally. Each worker runs ONE single-threaded
  # Stockfish and claims jobs with an atomic find_one_and_update, so N workers
  # analyse N different games in parallel and no individual game's analysis
  # changes -- unlike raising engine threads or removing searches, which move
  # the evals. docker-compose.yml already documents that N replicas are
  # supported; we were running 1 on a 4-vCPU box sitting ~49% idle while one
  # game took 150s of pure engine time.
  #
  # 2 by default: ~2 cores for analysis, the rest left for the API and Mongo.
  # Override with ANALYSIS_WORKERS=N ./scripts/deploy.sh
  #
  # analysis-express is one more on top, kept for a new student's first game
  # (docker-compose.yml). It may use 4 cores for a few seconds, so count it as
  # 4 when choosing N: on the 8-core box, N=4.
  ANALYSIS_WORKERS="${ANALYSIS_WORKERS:-2}"

  # Clear orphaned containers before recreating. When compose recreates a
  # container it first RENAMES the old one to <shortid>_<name>; if a previous
  # deploy died between the rename and the removal, that name is still held and
  # the next `compose up` aborts with "Conflict. The container name ... is
  # already in use". 2026-09-25: that aborted the whole command AFTER
  # chess-coach-backend had already been removed, so the site served HTTP 502
  # until the orphan was deleted by hand. The deploy correctly reported FAIL --
  # but a failure here means users are DOWN, unlike a failure in the
  # verification step below, where the release is already live.
  ORPHANS="$(docker ps -a --filter 'name=_smartchesscoach-analysis-worker'              --filter 'name=_smartchesscoach-analysis-express'              --filter 'name=_chess-coach-backend' --format '{{.ID}}' || true)"
  if [ -n "$ORPHANS" ]; then
    printf '    note  removing %s orphaned container(s) left by an earlier deploy
'       "$(printf '%s
' "$ORPHANS" | wc -l | tr -d ' ')"
    # shellcheck disable=SC2086
    docker rm -f $ORPHANS >/dev/null 2>&1 || true
  fi

  docker compose up -d --scale analysis-worker="$ANALYSIS_WORKERS" --scale analysis-express=1 backend analysis-worker analysis-express     || die "backend containers failed to start -- THE SITE IS DOWN, this is not a verification failure"
  ok "asked for $ANALYSIS_WORKERS analysis workers and 1 express worker"

  step "backend running the intended commit"
  for _ in $(seq 1 30); do
    RUNNING="$(docker exec chess-coach-backend printenv GIT_COMMIT 2>/dev/null || true)"
    [ -n "$RUNNING" ] && break
    sleep 2
  done
  [ "$RUNNING" = "$HEAD_SHA" ] \
    || die "container GIT_COMMIT=${RUNNING:-unset} but repo HEAD=$HEAD_SHA -- a stale image is running"
  ok "container GIT_COMMIT matches HEAD"
fi

# --- 4. frontend: --build is mandatory, and the bundle must actually change -
if [ "$TARGET" = "all" ] || [ "$TARGET" = "frontend" ]; then
  step "frontend bundle"
  BUNDLE_BEFORE="$(grep -oE 'main\.[a-f0-9]+\.js' "$DOCROOT/index.html" 2>/dev/null | head -1 || true)"

  # `build` is NOT optional: without it a stale builder image re-emits the old
  # bundle and the deploy looks clean while shipping nothing.
  docker compose build frontend-builder || die "frontend builder image failed to build"

  # The old message here said "docroot untouched" on failure. That was false and
  # it cost an outage on 2026-10-06: the builder deleted the live docroot before
  # copying, the copy never ran, chessguru.ai served a 500 to every visitor, and
  # this line reported that nothing had been touched. The publish step now stages
  # and swaps (scripts/publish_frontend_output.sh), but the message must not
  # claim anything it has not checked.
  if ! docker compose run --rm frontend-builder; then
    if [ -f "$DOCROOT/index.html" ]; then
      die "frontend build failed. The live docroot still has index.html, so the previous bundle is still being served."
    fi
    die "frontend build failed AND $DOCROOT/index.html is missing -- THE SITE IS DOWN. Restore a known-good build into $DOCROOT before anything else."
  fi

  # Belt and braces: a publish that exits 0 and leaves no index.html has still
  # taken the site down, and that is exactly the shape of the 2026-10-06 outage.
  [ -f "$DOCROOT/index.html" ]     || die "publish reported success but $DOCROOT/index.html is missing -- THE SITE IS DOWN."

  BUNDLE_AFTER="$(grep -oE 'main\.[a-f0-9]+\.js' "$DOCROOT/index.html" 2>/dev/null | head -1 || true)"
  [ -n "$BUNDLE_AFTER" ] || die "no bundle in $DOCROOT/index.html after build"
  if [ "$BUNDLE_BEFORE" = "$BUNDLE_AFTER" ]; then
    # Legitimate when a commit changes no frontend code -- but it is also
    # exactly what a stale builder looks like, so say so out loud.
    printf '    note  bundle unchanged (%s). Expected only if this commit\n' "$BUNDLE_AFTER"
    printf '          touched no frontend source.\n'
  else
    ok "bundle $BUNDLE_BEFORE -> $BUNDLE_AFTER"
  fi
fi

# --- 5. the site must actually answer --------------------------------------
step "health"
for _ in $(seq 1 30); do
  CODE="$(curl -s -o /dev/null -w '%{http_code}' "$HEALTH_URL" || true)"
  [ "$CODE" = "200" ] && break
  sleep 5
done
[ "$CODE" = "200" ] || die "$HEALTH_URL returned $CODE"
ok "$HEALTH_URL 200"

# --- 5b. the analysis workers: how many, from which image, and staying up ----
#
# Nothing else here can see a worker. The eight live checks read the queue,
# and a queue with nobody reading it looks healthy until it is long.
if [ "$TARGET" = "all" ] || [ "$TARGET" = "backend" ]; then
  step "analysis workers"
  check_workers() { # service, how many
    local ids want_image id restarts
    ids="$(docker compose ps -q --status running "$1")" || return 1
    [ "$(printf '%s' "$ids" | grep -c .)" = "$2" ] \
      || { printf '    note  %s: expected %s running, found %s\n' "$1" "$2" "$(printf '%s' "$ids" | grep -c .)"; return 1; }
    want_image="$(docker image inspect --format '{{.Id}}' "$(docker compose config --images "$1" | grep -- "$1\$")")" || return 1
    for id in $ids; do
      [ "$(docker inspect --format '{{.Image}}' "$id")" = "$want_image" ] \
        || { printf '    note  %s: a container is not on the image just built\n' "$1"; return 1; }
    done
    # One that dies at startup is "running" between its restarts.
    # shellcheck disable=SC2086
    restarts="$(docker inspect --format '{{.Id}} {{.RestartCount}}' $ids)"
    sleep 15
    # shellcheck disable=SC2086
    [ "$(docker inspect --format '{{.Id}} {{.RestartCount}}' $ids)" = "$restarts" ] \
      || { printf '    note  %s: a container keeps restarting\n' "$1"; return 1; }
  }
  for PAIR in "analysis-worker $ANALYSIS_WORKERS" "analysis-express 1"; do
    # shellcheck disable=SC2086
    check_workers $PAIR \
      || die "${PAIR% *} is wrong -- the site is up, but games may not be analysed"
    ok "$PAIR running, on the image just built"
  done
fi

# --- 6. prove a non-admin can reach the complete coaching journey ----------
step "strict deployment and non-admin journey verification"

# The gate's secrets live in .env, which is gitignored and never committed.
# Read them literally instead of sourcing the file: the fixture value is
# JSON containing braces and quotes, and `. ./.env` would let the shell
# brace-expand it and hand the verifier a mangled fixture.
if [ -f .env ]; then
  for SECRET_KEY in \
    DEPLOY_VERIFY_SESSION_TOKEN \
    DEPLOY_VERIFY_AUTH_TOKEN \
    DEPLOY_VERIFY_GAME_ID \
    PHASE8_VERIFICATION_FIXTURE_JSON \
    DEPLOY_VERIFY_BASE_URL
  do
    if [ -z "${!SECRET_KEY:-}" ]; then
      SECRET_VAL="$(sed -n "s/^${SECRET_KEY}=//p" .env | head -1)"
      [ -n "$SECRET_VAL" ] && export "$SECRET_KEY=$SECRET_VAL"
    fi
  done
fi
if [ -z "${DEPLOY_VERIFY_SESSION_TOKEN:-}" ] && [ -n "${DEPLOY_VERIFY_AUTH_TOKEN:-}" ]; then
  export DEPLOY_VERIFY_SESSION_TOKEN="$DEPLOY_VERIFY_AUTH_TOKEN"
  printf '    note  using legacy DEPLOY_VERIFY_AUTH_TOKEN value as a session cookie\n'
fi
for REQUIRED_SECRET in \
  DEPLOY_VERIFY_SESSION_TOKEN \
  DEPLOY_VERIFY_GAME_ID \
  PHASE8_VERIFICATION_FIXTURE_JSON
do
  [ -n "${!REQUIRED_SECRET:-}" ] \
    || die "$REQUIRED_SECRET is required for the deployment reach gate"
done

case "$TARGET" in
  all)
    REQUIRED_CHECKS="commit,bundle,health,auth,contract,queue,failures,journey"
    ;;
  backend)
    REQUIRED_CHECKS="commit,health,auth,contract,queue,failures,journey"
    ;;
  frontend)
    REQUIRED_CHECKS="bundle,health,auth,contract,queue,failures,journey"
    ;;
  *)
    die "unknown deploy target: $TARGET"
    ;;
esac

docker exec \
  -e DEPLOY_EXPECT_COMMIT="$HEAD_SHA" \
  -e DEPLOY_VERIFY_SESSION_TOKEN \
  -e DEPLOY_VERIFY_GAME_ID \
  -e PHASE8_VERIFICATION_FIXTURE_JSON \
  chess-coach-backend \
  python3 scripts/verify_deployment.py \
    --base-url "$VERIFY_BASE_URL" \
    --frontend-marker "phase8-transfer-verdict" \
    --require-checks "$REQUIRED_CHECKS" \
  || die "strict deployment verification failed; release is not live"
ok "strict checks passed, including the non-admin coaching journey"

# Keep the database the LAST thing the kernel kills, not the first.
#
# docker-compose.prod.yml carries `oom_score_adj: -500` for mongodb, and it
# has never applied: this script brings up `backend` and `analysis-worker`
# only, so the mongodb container is never recreated and keeps the HostConfig
# it was created with. `restart: always` then restarts it under that same
# config. On 2026-10-23 mongod was OOM-killed repeatedly on a box it shares
# with another product, at oom_score 731 against the workers' 668 -- the
# database was the most attractive target on the machine.
#
# Writing the kernel value directly needs no downtime and no recreate. It is
# lost whenever the mongodb container itself restarts, so it is re-applied on
# every deploy. The durable fix is one `docker compose up -d mongodb`, which
# is safe (the data is on the named volume smartchesscoach_mongodb_data) but
# interrupts the database for a few seconds, so it is not done from here.
#
# Never fails the deploy: the release is already verified by this point.
if MONGO_PID="$(docker inspect chess-coach-mongodb \
    --format '{{.State.Pid}}' 2>/dev/null)" \
   && [ -n "$MONGO_PID" ] && [ "$MONGO_PID" != "0" ] \
   && [ -w "/proc/$MONGO_PID/oom_score_adj" ]; then
  if echo -500 > "/proc/$MONGO_PID/oom_score_adj" 2>/dev/null; then
    ok "mongod protected from the OOM killer (score $(cat "/proc/$MONGO_PID/oom_score" 2>/dev/null))"
  else
    printf 'note: could not lower mongod oom_score_adj\n'
  fi
else
  printf 'note: mongod pid not readable; oom_score_adj left as it is\n'
fi

printf '\nDeployed %s at %s\n' "$TARGET" "$(git log -1 --format='%h %s' | cut -c1-64)"
