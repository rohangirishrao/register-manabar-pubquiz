# register-manabar-pubquiz

Quick script to register for [ManaBar](https://manabar.ch/en)'s weekly pub quiz automatically.

URL changes each week, so the script takes care of this.

## Setup

Clone the repo. Fill in your details in `config.example.json` and rename it to `config.json`.

The site posts registrations to its Directus CMS (`items/form_submissions`), so
the script does the same. Everything that changes weekly (form id and field
ids) is read from Directus (`items/events`, by slug).

Start the script a little before registration opens. It looks up the form 10
seconds before 12:00, then sends the registration at exactly 12:00:00. If the
form isn't up yet or the submission is rejected, it retries every second for up
to 2 minutes.

## Usage (recommended)

Install [pixi](https://pixi.prefix.dev/latest/).

Change directory to the repo.

```bash
pixi run python register_pubquiz.py                       # next Wednesday, sends at 12:00:00
pixi run python register_pubquiz.py 2026-09-30            # specific date
pixi run python register_pubquiz.py --send-at 12:00:00    # different send time
pixi run python register_pubquiz.py --dry-run             # build it, but don't send
```

To run it every Monday, add this to `crontab -e` (adjust the repo path; cron
needs the full path to pixi):

```
59 11 * * 1 cd /path/to/register-manabar-pubquiz && $HOME/.pixi/bin/pixi run python register_pubquiz.py >> cron.log 2>&1
```

A successful submission returns HTTP 204. Failures are shown in the console.