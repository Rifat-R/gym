# Gym log

A small self-hosted app for logging sets in the gym, replacing four Google Keep
notes. Django, server-rendered templates, htmx, SQLite. No build step.

- **Start session**: one button on the home page, then pick the day (Push,
  Pull, Leg, Arm). Later the same day the button reads "Continue Push day".
- **Pick an exercise**: search the day's list, or type a new name and add it.
  Each card shows last time; weight and reps start from the matching set.
- **Works with bad signal**: a set is saved on the phone first and sent when
  there is a connection. Opening the home page saves all four session pages
  for offline use. Adding a brand new exercise is the one thing that needs
  signal.
- **Activity**: month grid of gym days and a week streak.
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
  Names are kept as written; similar names are not merged.
- Each following line is one session, oldest first. Lines such as
  `--2 week break--`, `uni-`, `with rope-` become notes in the timeline.
- `66kg9reps,59kg10reps,8reps` is three sets; a set without a weight reuses the
  previous one. `45kg` alone is a set with reps unknown. `9,6,4` and
  `no assis 10reps` are bodyweight.
- Lines with a typo (`73kg5kg`, `70reps8reps`, `19kg9reps,5kg`) are imported
  as a best guess, keep their original text, and appear under **Review** until
  you confirm or fix them.

Run `./run.sh import --replace` after changing the parser: it re-imports the
undated history and leaves everything logged in the app alone.

The rules live in `log/parsing.py` (one line) and `log/keep.py` (sections), with
the real awkward lines as test cases in `log/tests/test_parsing.py`.

## Deploying on the Raspberry Pi

These steps are written from the configuration in `deploy/`; the app was tested
in production mode under gunicorn on a laptop, not on a Pi or through a tunnel.

1. Get the code and data onto the Pi (the `data/` folder is not in git, copy it
   with `scp -r data pi@raspberrypi:gym-web/` if you want the imported history).
2. Install and configure:

   ```sh
   cd ~/gym-web
   uv sync --no-dev
   cp deploy/env.example .env        # set GYM_SECRET_KEY and GYM_HOST
   uv run --no-dev python manage.py migrate
   uv run --no-dev python manage.py collectstatic --noinput
   uv run --no-dev python manage.py createsuperuser
   ```

3. Service (edit the user and paths in the unit files first):

   ```sh
   sudo cp deploy/gym-web.service deploy/gym-backup.service deploy/gym-backup.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now gym-web.service gym-backup.timer
   curl -I -H "Host: gym.example.com" http://127.0.0.1:8000/login/    # your GYM_HOST; expect 200
   ```

4. Cloudflare Tunnel (domain on Cloudflare). See
   <https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/>.
   In outline:

   ```sh
   cloudflared tunnel login
   cloudflared tunnel create gym
   cloudflared tunnel route dns gym gym.example.com
   ```

   `/etc/cloudflared/config.yml`:

   ```yaml
   tunnel: <tunnel id>
   credentials-file: /home/pi/.cloudflared/<tunnel id>.json
   ingress:
     - hostname: gym.example.com
       service: http://127.0.0.1:8000
     - service: http_status:404
   ```

   Then `sudo cloudflared service install`. Turn on "Always Use HTTPS" for the
   zone in the Cloudflare dashboard.

5. On the phone, open the site, log in, and use "Add to Home screen". Open each
   routine page once so it is saved for offline use.

After pulling new code: `uv sync --no-dev`, `migrate`, `collectstatic`, then
`sudo systemctl restart gym-web`.

### Security notes

- Everything except the login page needs the single account. There is no
  sign-up.
- gunicorn listens on `127.0.0.1` only, so the tunnel is the only way in. Five
  failed logins from one address lock that address out for an hour
  (`django-axes`); `manage.py axes_reset` clears it.
- `/admin/` is enabled for fixing data by hand.

### Backups

`gym-backup.timer` runs `manage.py backup_db` nightly: a consistent copy in
`data/backups/`, 14 kept. Those copies sit on the same SD card, so copy the
folder somewhere else now and then.

## Settings

Environment variables, or a `.env` file next to `manage.py`:

| Name | Meaning |
|---|---|
| `GYM_DEBUG=1` | development mode (what `run.sh` writes into `.env`; leave it out on the Pi) |
| `GYM_SECRET_KEY` | required unless `GYM_DEBUG=1` |
| `GYM_HOST` | public hostname, e.g. `gym.example.com` |
| `GYM_DATA_DIR` | folder holding `db.sqlite3` (default `./data`) |
| `GYM_TIME_ZONE` | default `Europe/London` |
