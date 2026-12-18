#!/bin/sh
# Run this on the deploy host itself, on a schedule (cron, every 5-10
# minutes), not inside the app container. Recreating the container requires
# control of the host's Docker daemon; the "obvious" way to give a container
# that is mounting /var/run/docker.sock into it, which hands that container
# root-equivalent control of the whole host -- a real privilege escalation
# just to save an SSH session. A host-side cron job running the same
# `docker compose` commands you'd type by hand keeps that privilege where
# it already belongs.
#
# The host never builds. GitHub Actions builds the image on every push to prod
# (.github/workflows/image.yml) and pushes it to ghcr.io as `latest`. Each run:
#   1. syncs this checkout to origin/prod, so compose and this script stay
#      current (deferred while a scrape is running);
#   2. pulls the `prod` image: through TrueNAS's saved registry login
#      (`midclt call app.image.pull`) when midclt exists, otherwise with
#      `docker compose pull` (then docker must be logged in to ghcr.io as the
#      cron user);
#   3. recreates the container when the image or the checkout changed.
# Comparing against the running container, not "did the pull fetch anything",
# means an update deferred below is picked up again on the next run. A failed
# pull keeps the current container running and is retried next run, which
# also covers the minutes between a prod merge and the image being published.
#
# SECURITY: whatever lands on prod is built and run on this host, with the
# deploy credentials in .env in scope. That branch must stay protected (pull
# request required, no force-push, only the maintainer can merge).
# NETLIFY_AUTH_TOKEN/NETLIFY_SITE_ID come from a .env file in this same
# directory, which git never touches (it is untracked).
set -eu

DEPLOY_BRANCH="${DEPLOY_BRANCH:-prod}"
SERVICE=jobfinder
cd "$(dirname "$0")"
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0="$(pwd)"
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

scrape_running() {
    [ -n "$(docker compose exec -T "$SERVICE" find jobfinder.db.run-lock -mmin -30 2>/dev/null || true)" ]
}

# 1. Keep the checkout (compose file, this script) on origin/prod.
CHECKOUT_MOVED=0
git fetch origin "$DEPLOY_BRANCH" --quiet
LOCAL_HEAD=$(git rev-parse HEAD)
REMOTE_HEAD=$(git rev-parse "origin/$DEPLOY_BRANCH")
if [ "$LOCAL_HEAD" != "$REMOTE_HEAD" ]; then
    if scrape_running; then
        echo "$(now) $DEPLOY_BRANCH moved but a scrape is in progress, deferring"
        exit 0
    fi
    echo "$(now) $DEPLOY_BRANCH moved ($LOCAL_HEAD -> $REMOTE_HEAD), syncing checkout"
    git reset --hard "origin/$DEPLOY_BRANCH" --quiet
    CHECKOUT_MOVED=1
fi

# 2. Pull the image.
IMAGE=$(docker compose config --images "$SERVICE")
if command -v midclt > /dev/null 2>&1; then
    PULL="midclt call -j app.image.pull {\"image\":\"$IMAGE\"}"
    pull() { midclt call -j app.image.pull "{\"image\":\"$IMAGE\"}" > /dev/null 2>&1; }
else
    PULL="docker compose pull $SERVICE"
    pull() { docker compose pull --quiet "$SERVICE"; }
fi
if ! pull; then
    echo "$(now) pull failed ($PULL): image not published yet, network, or registry login; keeping the current container" >&2
    exit 1
fi

# 3. Recreate when something changed.
PULLED_ID=$(docker image inspect --format '{{.Id}}' "$IMAGE")
CONTAINER=$(docker compose ps --quiet "$SERVICE")
RUNNING_ID=""
if [ -n "$CONTAINER" ]; then
    RUNNING_ID=$(docker inspect --format '{{.Image}}' "$CONTAINER")
fi
if [ "$PULLED_ID" = "$RUNNING_ID" ] && [ "$CHECKOUT_MOVED" -eq 0 ]; then
    echo "$(now) image unchanged, skipping restart"
    exit 0
fi
if scrape_running; then
    echo "$(now) new image pulled but a scrape is in progress, deferring restart"
    exit 0
fi
echo "$(now) restarting (image ${RUNNING_ID:-none} -> $PULLED_ID)"
docker compose up -d --pull never "$SERVICE"
docker image prune --force \
    --filter "label=org.opencontainers.image.source=https://github.com/seanfinchg/jobs.seanfinch.com" \
    > /dev/null || true
