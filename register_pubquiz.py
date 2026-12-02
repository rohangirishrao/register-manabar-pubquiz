#!/usr/bin/env python3
"""
Auto-register for the ManaBar Pub Quiz.

Reads the event's registration form from Directus (the CMS behind manabar.ch)
and submits your details from config.json, the same way the website does.

Start it a bit before registration opens (e.g. 11:59). It looks up the form
shortly before SEND_TIME, then sends the registration exactly at SEND_TIME.
"""

import sys
import json
import time
import argparse
import datetime as dt
from pathlib import Path

import requests

BASE_URL = "https://manabar.ch"
DIRECTUS_URL = "https://directus.manabar.ch"
EVENTS_URL = DIRECTUS_URL + "/items/events"
SUBMIT_URL = DIRECTUS_URL + "/items/form_submissions"
QUIZ_WEEKDAY = 2  # Monday=0 ... Wednesday=2
LANGUAGE = "en"
CONFIG_FILE = Path(__file__).with_name("config.json")

SEND_TIME = dt.time(12, 0, 0)  # when registration opens
PREPARE_AHEAD = 10             # look up the form this many seconds before SEND_TIME
RETRY_INTERVAL = 1             # seconds between attempts
RETRY_MAX_WAIT = 120           # keep trying for 2 minutes after SEND_TIME

# Directus field name -> key in config.json
FIELD_TO_CONFIG = {
    "name": "name",
    "email": "email",
    "team_name": "team",
    "amount_people": "group_size",
    "message": "message",
}
REQUIRED_KEYS = ["name", "email", "team", "group_size"]


def now_str() -> str:
    return dt.datetime.now().strftime("%H:%M:%S.%f")[:-3]


def parse_args():
    parser = argparse.ArgumentParser(description="Register for the ManaBar pub quiz.")
    parser.add_argument("date", nargs="?", type=dt.date.fromisoformat,
                        help="quiz date (YYYY-MM-DD), default: next Wednesday")
    parser.add_argument("--send-at", type=dt.time.fromisoformat, default=SEND_TIME,
                        help="time to send the registration (HH:MM:SS), default: 12:00:00")
    parser.add_argument("--dry-run", action="store_true",
                        help="build the registration but don't send it")
    return parser.parse_args()


def load_config() -> dict:
    if not CONFIG_FILE.exists():
        sys.exit(
            f"! {CONFIG_FILE.name} not found. Copy config.example.json to "
            f"config.json and fill it in."
        )
    with CONFIG_FILE.open(encoding="utf-8") as fh:
        cfg = json.load(fh)
    missing = [k for k in REQUIRED_KEYS if not cfg.get(k)]
    if missing:
        sys.exit(f"! config.json is missing values for: {', '.join(missing)}")
    return cfg


def next_quiz_date(weekday: int = QUIZ_WEEKDAY) -> dt.date:
    """Date of the next occurrence of `weekday` (today counts if it matches)."""
    today = dt.date.today()
    days_ahead = (weekday - today.weekday()) % 7
    return today + dt.timedelta(days=days_ahead)


def sleep_until(moment: dt.datetime):
    seconds = (moment - dt.datetime.now()).total_seconds()
    if seconds > 0:
        time.sleep(seconds)


def fetch_form(session: requests.Session, slug: str):
    """Return (form_id, fields) for the event, or None if there's no form yet.

    Each event has a `content` list; the registration form is the entry whose
    collection is "form". Its fields are stored per language in `translations`.
    """
    resp = session.get(
        EVENTS_URL,
        params={
            "filter[slug][_eq]": slug,
            "fields": "content.collection,content.item.id,"
                      "content.item.translations.languages_code,"
                      "content.item.translations.fields.*",
        },
        timeout=10,
    )
    resp.raise_for_status()
    events = resp.json().get("data") or []
    if not events:
        return None

    for block in events[0].get("content") or []:
        if block.get("collection") != "form":
            continue
        translations = block["item"].get("translations") or []
        for translation in translations:
            if translation.get("languages_code", "").startswith(LANGUAGE):
                if translation.get("fields"):
                    return block["item"]["id"], translation["fields"]
    return None


def wait_for_form(session: requests.Session, slug: str, deadline: dt.datetime):
    """Check Directus every RETRY_INTERVAL seconds until the form exists."""
    attempt = 0
    while True:
        attempt += 1
        try:
            form = fetch_form(session, slug)
            if form is not None:
                print(f"[{now_str()}] lookup {attempt}: form is live", flush=True)
                return form
            reason = "no form for this event yet"
        except requests.RequestException as exc:
            reason = f"request failed ({exc.__class__.__name__})"

        if dt.datetime.now() >= deadline:
            sys.exit(f"[{now_str()}] ! Gave up after {attempt} lookups: {reason}.")
        print(f"[{now_str()}] lookup {attempt}: {reason}, retrying", flush=True)
        time.sleep(RETRY_INTERVAL)


def build_answers(fields: list, cfg: dict, date: dt.date) -> list:
    """Pair each form field with its value, like the website's form does."""
    answers = []
    for field in fields:
        if field.get("type") == "hidden":
            # The website fills "{{date}}" with the event date.
            value = (field.get("value") or "").replace("{{date}}", date.isoformat())
        elif field.get("name") in FIELD_TO_CONFIG:
            value = cfg.get(FIELD_TO_CONFIG[field["name"]], "")
        else:
            print(f"  ! Field {field.get('name')!r} has no config mapping — sending empty.")
            value = ""
        answers.append({"field": str(field["id"]), "value": value})
    return answers


def submit(session: requests.Session, payload: dict, deadline: dt.datetime) -> bool:
    """Send the registration, retrying every RETRY_INTERVAL seconds until accepted.

    Only retries when the server clearly rejected the request or it never
    reached the server. If the server got it but didn't answer in time, we stop
    instead, because retrying could register you twice.
    """
    attempt = 0
    while True:
        attempt += 1
        print(f"[{now_str()}] submit {attempt}: sending", flush=True)
        try:
            result = session.post(SUBMIT_URL, json=payload, timeout=10)
            if result.status_code == 204:
                print(f"[{now_str()}] submit {attempt}: HTTP 204, registered", flush=True)
                return True
            reason = f"HTTP {result.status_code}: {result.text[:200]}"
        except requests.ReadTimeout:
            print(f"[{now_str()}] ! Server didn't answer in time. Not retrying, "
                  f"it may have gone through — check your email.", flush=True)
            return False
        except requests.RequestException as exc:
            reason = f"request failed ({exc.__class__.__name__})"

        if dt.datetime.now() >= deadline:
            print(f"[{now_str()}] ! Gave up after {attempt} submits: {reason}", flush=True)
            return False
        print(f"[{now_str()}] submit {attempt}: {reason}, retrying", flush=True)
        time.sleep(RETRY_INTERVAL)


def main():
    args = parse_args()
    cfg = load_config()

    date = args.date or next_quiz_date()
    slug = f"weekly-pub-quiz-{date.isoformat()}"
    send_at = dt.datetime.combine(dt.date.today(), args.send_at)
    deadline = send_at + dt.timedelta(seconds=RETRY_MAX_WAIT)
    print(f"[{now_str()}] Quiz date : {date:%A %d %B %Y}")
    print(f"[{now_str()}] Event URL : {BASE_URL}/{LANGUAGE}/event/{slug}")
    print(f"[{now_str()}] Sending at: {send_at:%H:%M:%S}", flush=True)

    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (pub-quiz-registration-script)",
            "Origin": BASE_URL,
            "Referer": BASE_URL + "/",
        }
    )

    # Look up the form shortly before sending, so the connection is still open.
    sleep_until(send_at - dt.timedelta(seconds=PREPARE_AHEAD))
    form_id, fields = wait_for_form(session, slug, deadline)
    payload = {
        "form": form_id,
        "answers": build_answers(fields, cfg, date),
        "data_policy": True,
    }
    print(json.dumps(payload, indent=2, ensure_ascii=False))

    if args.dry_run:
        sleep_until(send_at)
        print(f"[{now_str()}] Dry run: would send now, not submitting.")
        return

    sleep_until(send_at)
    if not submit(session, payload, deadline):
        sys.exit(1)


if __name__ == "__main__":
    main()
