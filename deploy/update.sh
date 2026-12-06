#!/usr/bin/env bash
# Puts the latest commit on GitHub's main live on this Pi. gym-update.timer
# runs it every minute; `./run.sh deploy` on the laptop runs it straight away.
#
# - Nothing new on main: does nothing.
# - A new commit: its tests run in a scratch copy first, so the live app is
#   not touched by a commit that fails them. If they pass, the database is
#   backed up and the live folder moves to it: install, migrate, collect static files,
#   refresh the services and restart the app. If the app then does not answer,
#   it goes back to the commit that was running.
# - A commit that failed is remembered and not retried; the next push is.
#
# Log: ~/gym-web/deploy.log (test output of the last attempt: .deploy-tests.log).
# Do not edit files in ~/gym-web on the Pi: each deploy resets them to main.

set -euo pipefail

# Everything runs inside main(), so bash has read the whole script before a
# deploy rewrites this file.
main() {
    export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
    REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
    cd "$REPO"

    # Skip this run if the last one is still going.
    exec 9>"$REPO/.deploy.lock"
    flock -n 9 || exit 0

    git fetch --quiet origin main || exit 0  # no internet: try again next minute
    local current latest
    current="$(git rev-parse HEAD)"
    latest="$(git rev-parse origin/main)"
    [ "$current" = "$latest" ] && exit 0
    [ "$latest" = "$(cat .deploy-failed 2>/dev/null)" ] && exit 0

    log "Testing ${latest:0:7} (running ${current:0:7})"
    if ! run_tests "$latest"; then
        echo "$latest" >.deploy-failed
        log "Tests failed on ${latest:0:7}; still on ${current:0:7} (see .deploy-tests.log)"
        exit 1
    fi

    # Today's backup, taken before the new code can migrate the database.
    .venv/bin/python manage.py backup_db --keep 14 >/dev/null
    if switch_to "$latest" && healthy; then
        rm -f .deploy-failed
        log "Deployed ${latest:0:7}: $(git log -1 --format=%s)"
    else
        echo "$latest" >.deploy-failed
        log "${latest:0:7} did not start; going back to ${current:0:7}"
        if switch_to "$current" && healthy; then
            log "Back on ${current:0:7}"
        else
            log "The app is not answering: journalctl --user-unit gym-web"
        fi
        exit 1
    fi
}

run_tests() {
    local tmp
    tmp="$(mktemp -d)"
    git archive "$1" | tar -x -C "$tmp"
    local ok=0
    (cd "$tmp" && uv sync --frozen --quiet && uv run --frozen pytest -q) >.deploy-tests.log 2>&1 || ok=1
    rm -rf "$tmp"
    return "$ok"
}

# Called inside `if`, where set -e does not apply: every step checks itself.
switch_to() {
    # Only tracked files change: data/ and .env are not in git.
    git reset --hard --quiet "$1" || return 1
    uv sync --frozen --no-dev --quiet || return 1
    .venv/bin/python manage.py migrate --no-input -v 0 || return 1
    .venv/bin/python manage.py collectstatic --no-input -v 0 || return 1
    mkdir -p ~/.config/systemd/user || return 1
    install -m 644 deploy/*.service deploy/*.timer ~/.config/systemd/user/ || return 1
    systemctl --user daemon-reload || return 1
    systemctl --user enable --quiet gym-web.service || return 1
    systemctl --user enable --now --quiet gym-backup.timer gym-update.timer || return 1
    if [ -f ~/.cloudflared/config.yml ]; then
        systemctl --user enable --now --quiet gym-tunnel.service || return 1
    fi
    systemctl --user restart gym-web.service
}

healthy() {
    local host code
    host="$(sed -n 's/^GYM_HOST=//p' .env)"
    for _ in $(seq 20); do
        sleep 1
        code="$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $host" -H "X-Forwarded-Proto: https" \
            http://127.0.0.1:8000/login/ || true)"
        [ "$code" = 200 ] && return 0
    done
    return 1
}

log() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') $*" | tee -a "$REPO/deploy.log"
}

main "$@"
exit
