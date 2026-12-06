#!/usr/bin/env bash
# One command for the usual jobs.
#
#   ./run.sh            set up if needed, then start the app
#   ./run.sh import     import the Keep notes in data/keep/
#   ./run.sh user       create (another) login
#   ./run.sh test       run the tests
#   ./run.sh manage …   any manage.py command
#
# PORT=9000 ./run.sh    use another port (default 8000)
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
  *)      sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 1 ;;
esac
