#!/usr/bin/env bash
# One command for the usual jobs.
#
#   ./run.sh            set up if needed, then start the app
#   ./run.sh import     import the Keep notes in data/keep/
#   ./run.sh user       create (another) login
#   ./run.sh test       run the tests
#   ./run.sh manage …   any manage.py command
#   ./run.sh deploy     copy the code to the Pi and restart it there
#
# PORT=9000 ./run.sh    use another port (default 8000)
# GYM_PI=user@host      where deploy goes (or a GYM_PI= line in .env)
set -euo pipefail
cd "$(dirname "$0")"

command -v uv >/dev/null || { echo "uv is not installed: https://docs.astral.sh/uv/" >&2; exit 1; }

# Development settings live in .env (not in git). On the Pi, .env holds
# GYM_SECRET_KEY and GYM_HOST instead: see deploy/env.example.
if [ ! -f .env ]; then
  printf 'GYM_DEBUG=1\n' > .env
  echo "Created .env with GYM_DEBUG=1"
fi

manage() { uv run python manage.py "$@"; }
count() { manage shell -c "$1" 2>/dev/null | tail -1; }

import_notes() {
  shopt -s nullglob
  local files=() rest=() f day
  # Order on the home page follows the order of the files.
  for day in Push Pull Leg Arm; do files+=(data/keep/"$day day_"*.html); done
  for f in data/keep/*.html; do
    [[ " ${files[*]} " == *" $f "* ]] || rest+=("$f")
  done
  files+=("${rest[@]}")
  if [ ${#files[@]} -eq 0 ]; then
    echo "No notes found. Put the Google Keep HTML exports in data/keep/ first." >&2
    return 1
  fi
  manage import_keep "${files[@]}" "$@"
}

# Copy the code (not data/ or .env, which live on the Pi) to ~/gym-web on the
# Pi, then install, migrate and restart there. The tests run first, so a
# broken change does not reach the gym.
deploy() {
  local pi="${GYM_PI:-$(sed -n 's/^GYM_PI=//p' .env 2>/dev/null)}"
  if [ -z "$pi" ]; then
    echo "Say where the Pi is: GYM_PI=user@host ./run.sh deploy (or add GYM_PI=user@host to .env)" >&2
    return 1
  fi
  [ "${1:-}" = "--skip-tests" ] || uv run pytest -q
  rsync -az --delete \
    --exclude .git/ --exclude .venv/ --exclude __pycache__/ --exclude .pytest_cache/ \
    --exclude /data/ --exclude /staticfiles/ --exclude .env \
    ./ "$pi:gym-web/"
  ssh "$pi" 'bash -s' <<'REMOTE'
set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"
cd ~/gym-web
[ -f .env ] || { echo "No ~/gym-web/.env on the Pi yet: see deploy/env.example" >&2; exit 1; }
uv sync --no-dev --quiet
uv run --no-dev python manage.py migrate --no-input -v 0
uv run --no-dev python manage.py collectstatic --no-input -v 0
mkdir -p ~/.config/systemd/user
install -m 644 deploy/*.service deploy/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now gym-web.service gym-backup.timer
systemctl --user restart gym-web.service
if [ -f ~/.cloudflared/config.yml ]; then systemctl --user enable --now gym-tunnel.service; fi
sleep 2
code=$(curl -s -o /dev/null -w '%{http_code}' -H "X-Forwarded-Proto: https" \
  -H "Host: $(sed -n 's/^GYM_HOST=//p' .env)" http://127.0.0.1:8000/login/)
[ "$code" = 200 ] && echo "Deployed: the app answers on the Pi." || { echo "The app answered $code: journalctl --user -u gym-web" >&2; exit 1; }
REMOTE
}

case "${1:-serve}" in
  serve)
    uv sync --quiet
    manage migrate --no-input -v 0
    if [ "$(count 'from log.models import Routine; print(Routine.objects.count())')" = "0" ] \
       && compgen -G "data/keep/*.html" >/dev/null; then
      echo "Importing your notes from data/keep/ ..."
      import_notes
    fi
    if [ "$(count 'from django.contrib.auth import get_user_model as u; print(u().objects.count())')" = "0" ]; then
      echo "No login yet. Choose a username and password:"
      manage createsuperuser
    fi
    port="${PORT:-8000}"
    ip="$(hostname -I 2>/dev/null | awk '{print $1}' || true)"
    echo
    echo "  This computer:  http://localhost:$port/"
    [ -n "$ip" ] && echo "  Phone on wifi:  http://$ip:$port/"
    echo
    exec uv run python manage.py runserver "0.0.0.0:$port"
    ;;
  import) shift; import_notes "$@" ;;
  user)   manage createsuperuser ;;
  test)   shift; uv run pytest "$@" ;;
  manage) shift; manage "$@" ;;
  deploy) shift; deploy "$@" ;;
  *)      sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
