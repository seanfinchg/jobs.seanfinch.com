#!/bin/sh
set -eu

# Run this on the deploy host itself, on a schedule (cron, every 5-10
# minutes), not inside the app container. Recreating the container requires
# control of the host's Docker daemon; the "obvious" way to give a container
# that is mounting /var/run/docker.sock into it, which hands that container
# root-equivalent control of the whole host -- a real privilege escalation
# just to save an SSH session. A host-side cron job running the same
# `docker compose` commands you'd type by hand keeps that privilege where
# it already belongs.
#
# The host never builds and needs no git checkout: GitHub Actions builds the
# image on every push to prod (.github/workflows/image.yml) and pushes it to
# ghcr.io as `prod`. This only pulls that tag and recreates the container when
# the pulled image differs from the one the container is running. Comparing
# against the running container, not "did the pull fetch anything", means an
# update deferred below is picked up again on the next run.
#
# The pull needs this host's docker logged in to ghcr.io (a read:packages
# token) as the user cron runs this as.
#
# SECURITY: whatever lands on prod is built and run on this host, with the
# deploy credentials in .env in scope. That branch must stay protected (pull
# request required, no force-push, only the maintainer can merge).
SERVICE=jobfinder

cd "$(dirname "$0")"

# NETLIFY_AUTH_TOKEN/NETLIFY_SITE_ID come from a .env file in this same
# directory (docker compose loads it automatically) rather than being passed
# inline here, so a cron-triggered run picks them up the same way a manual
# `docker compose up` would -- cron jobs don't inherit your shell
# environment, so anything passed inline on the command line only would
# silently vanish the moment this runs unattended.

if ! docker compose pull --quiet "$SERVICE"; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) pull failed (network, or ghcr.io login missing), keeping the current container" >&2
    exit 1
fi

IMAGE=$(docker compose config --images "$SERVICE")
PULLED_ID=$(docker image inspect --format '{{.Id}}' "$IMAGE")
CONTAINER=$(docker compose ps --quiet "$SERVICE")
RUNNING_ID=""
if [ -n "$CONTAINER" ]; then
    RUNNING_ID=$(docker inspect --format '{{.Image}}' "$CONTAINER")
fi

if [ "$PULLED_ID" = "$RUNNING_ID" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) image unchanged, skipping restart"
    exit 0
fi

# `docker compose up -d` recreates the container outright, which kills
# whatever engine.run() was doing mid-flight -- and since a scrape has no
# per-board checkpoint, the next start re-fetches every board from #1, not
# just the ones it hadn't reached yet. Repeatedly interrupting a scrape this
# way is exactly the repeated-request pattern that gets a client
# rate-limited by the sites it scrapes.
# engine.py's own run-lock (jobfinder.db.run-lock, next to the db inside the
# container -- not on the shared volume, hence checking via `exec` rather
# than a host-side file test) already exists to stop concurrent runs; reused
# here as "is a scrape actually in flight right now." `find -mmin -30`
# matches engine.py's own RUN_LOCK_MAX_AGE_SECONDS (30 minutes -- the lock's
# mtime is touched on every board completion now, so this measures "no
# activity recently," not "running longer than X"; a real run can legitimately
# take many hours). A container that isn't running at all (first-ever
# deploy) fails this check too, which correctly falls through to recreating
# since there's nothing to interrupt.
LIVE_LOCK=$(docker compose exec -T "$SERVICE" find jobfinder.db.run-lock -mmin -30 2>/dev/null || true)
if [ -n "$LIVE_LOCK" ]; then
    echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) new image pulled but a scrape is in progress, deferring restart"
    exit 0
fi

echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) new image ($RUNNING_ID -> $PULLED_ID), restarting"
docker compose up -d "$SERVICE"

# Each pull of a new `prod` leaves the previous image untagged. Drop those,
# scoped to this repo's images by the source label image.yml sets.
docker image prune --force \
    --filter "label=org.opencontainers.image.source=https://github.com/seanfinchg/jobs.seanfinch.com" \
    > /dev/null || true
