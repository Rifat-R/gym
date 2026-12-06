# Gym log

A small self-hosted app for logging sets in the gym, replacing four Google Keep
notes. Django, server-rendered templates, htmx, SQLite. No build step.

- **Start session**: one button on the home page, then pick the day (Push,
  Pull, Leg, Arm). Later the same day the button reads "Continue Push day".
- **Pick an exercise**: search the day's list, or type a new name and add it.
  Each card shows last time; weight and reps start from the matching set.
- **Notes to yourself**: each exercise has a note (seat, setting, a video
  link) shown when you open it. "Edit name or note" on the card changes the
  name, the note or the day it belongs to.
- **Works with bad signal**: a set is saved on the phone first and sent when
  there is a connection. Opening the home page saves all four session pages
  for offline use. Adding a brand new exercise is the one thing that needs
  signal.
- **Month grid** on the home page: the days you went, tap one to see what
  you did.
- **History**: the Keep notes are imported as undated history, so "last time"
  is right from day one.

## Run it locally

```sh
./run.sh
```

The first run installs the dependencies, writes `.env` with `GYM_DEBUG=1`,
creates the database, imports the notes in `data/keep/` (Push, Pull, Leg, Arm,
which is also the order on the home page) and asks for a username and password.
After that it just starts the app and prints the address for this computer and
for a phone on the same wifi.

| Command | Does |
|---|---|
| `./run.sh` | set up if needed, then start the app on port 8000 (`PORT=9000 ./run.sh` for another) |
| `./run.sh import --dry-run` | show how the notes would be read, without saving |
| `./run.sh import --replace` | re-import the notes after a parser change |
| `./run.sh user` | create another login |
| `./run.sh test` | run the tests |
| `./run.sh manage …` | any `manage.py` command |

Over plain `http://` on the wifi address the phone's browser will not install
the offline support (browsers only allow that on HTTPS or `localhost`), so sets
need a connection there. Through the Cloudflare Tunnel it is HTTPS and works.

`data/` (database, notes, backups) and `.env` are not in git.

## Importing the notes

`import_keep` reads the HTML export of each note. The file name up to the first
`_` becomes the routine name.

- A text line after a blank line, followed by a set line, starts an exercise.
- Headers are tidied with the hand-written table in `log/tidy.py`:
  `Legpress 4 holes visible` becomes the exercise "Leg press" with the note
  "4 holes visible". Headers not in the table only get a capital letter. Two
  headers with the same clean name in one note become one exercise, the lower
  (older) block first. `--dry-run` lists every change.
- Each following line is one session, oldest first. Lines such as
  `--2 week break--`, `uni-`, `with rope-` become notes in the timeline.
- `66kg9reps,59kg10reps,8reps` is three sets; a set without a weight reuses the
  previous one. `45kg` alone is a set with reps unknown. `9,6,4` and
  `no assis 10reps` are bodyweight.
- Lines with a typo (`73kg5kg`, `70reps8reps`, `19kg9reps,5kg`) are imported
  as a best guess, keep their original text, and appear under **Review** until
  you confirm or fix them.

Run `./run.sh import --replace` after changing the parser or the table: it
re-imports the undated history and leaves everything logged in the app alone,
including any name or note you have edited there.

The rules live in `log/parsing.py` (one line), `log/keep.py` (sections) and
`log/tidy.py` (names), with
the real awkward lines as test cases in `log/tests/test_parsing.py`.

## Deploying on the Raspberry Pi

The app runs on the Pi as user services (no `sudo` needed) and is reached
through a Cloudflare Tunnel at `https://<GYM_HOST>`. Nothing is opened on the
router: the Pi connects out to Cloudflare.

| Service (`systemctl --user …`) | Does |
|---|---|
| `gym-web` | gunicorn on `127.0.0.1:8000` |
| `gym-tunnel` | `cloudflared`, settings in `~/.cloudflared/config.yml` |
| `gym-backup.timer` | nightly copy of the database into `data/backups/` |

They start at boot because "linger" is on for the user
(`loginctl enable-linger`).

### Updating

```sh
./run.sh deploy
```

Runs the tests, copies the code to `~/gym-web` on the Pi (never `data/` or
`.env`), then installs, migrates, collects static files, refreshes the service
files and restarts the app. It reads the Pi's address from `GYM_PI=user@host`
in your local `.env`.

### Setting up a new Pi

1. Install uv, then copy the data once (the database lives on the Pi from then
   on; copy it with SQLite's backup, not while it is being written):

   ```sh
   curl -LsSf https://astral.sh/uv/install.sh | sh
   mkdir -p ~/gym-web/data          # then scp db.sqlite3 and keep/ into it
   loginctl enable-linger
   ```

2. Write `~/gym-web/.env` on the Pi from `deploy/env.example` (a new
   `GYM_SECRET_KEY`, and `GYM_HOST`), then run `./run.sh deploy` from the
   laptop.
3. Tunnel. Install `cloudflared` into `~/.local/bin` (the `cloudflared-linux-arm64`
   file from its GitHub releases), then:

   ```sh
   cloudflared tunnel login            # open the link, pick the domain
   cloudflared tunnel create gym
   cloudflared tunnel route dns gym gym.example.com
   ```

   `~/.cloudflared/config.yml`:

   ```yaml
   tunnel: <tunnel id>
   credentials-file: /home/<user>/.cloudflared/<tunnel id>.json
   ingress:
     - hostname: gym.example.com
       service: http://127.0.0.1:8000
     - service: http_status:404
   ```

   Run `./run.sh deploy` again: it starts `gym-tunnel` once that file exists.
4. On the phone, open the site, log in, and use "Add to Home screen". Opening
   the home page with signal saves the day pages for use in the gym.

Logs: `journalctl --user -u gym-web` (or `-u gym-tunnel`). Check from the Pi:
`curl -I -H "Host: <GYM_HOST>" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/login/`
should say 200.

### Security notes

- Everything except the login page needs the single account. There is no
  sign-up.
- gunicorn listens on `127.0.0.1` only, so the tunnel is the only way in, and
  `http://` is redirected to `https://` by the app. Five
  failed logins from one address lock that address out for an hour
  (`django-axes`); `manage.py axes_reset` clears it.
- `/admin/` is enabled for fixing data by hand.

### Backups

`gym-backup.timer` runs `manage.py backup_db` nightly at 03:30: a consistent copy in
`data/backups/`, 14 kept. Those copies sit on the same SD card, so copy the
folder somewhere else now and then.

## Settings

Environment variables, or a `.env` file next to `manage.py`:

| Name | Meaning |
|---|---|
| `GYM_DEBUG=1` | development mode (what `run.sh` writes into `.env`; leave it out on the Pi) |
| `GYM_PI` | laptop only: `user@host` that `./run.sh deploy` copies to |
| `GYM_SECRET_KEY` | required unless `GYM_DEBUG=1` |
| `GYM_HOST` | public hostname, e.g. `gym.example.com` |
| `GYM_DATA_DIR` | folder holding `db.sqlite3` (default `./data`) |
| `GYM_TIME_ZONE` | default `Europe/London` |
