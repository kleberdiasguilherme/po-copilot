"""Pilot invites and the aggregated pilot report (F9-S1, US-090 and US-091).

Usage (from the repo root, with DATABASE_URL in apps/api/.env):

    apps/api/.venv/Scripts/python.exe apps/api/scripts/pilot_admin.py create --label pilot-1
    apps/api/.venv/Scripts/python.exe apps/api/scripts/pilot_admin.py list
    apps/api/.venv/Scripts/python.exe apps/api/scripts/pilot_admin.py report --write

`create` prints the invite code ONCE: the database keeps only its sha256. Send
it to the pilot in a private message (docs/pilot.md). The label is a pseudonym
(pilot-1, pilot-2), never a name.

`report` prints the aggregated numbers (counts, times and ratings only, never
text a pilot typed). With --write it saves them to
docs/pilot/pilot-metrics-<date>.json, the source F9-S2's case study cites.

Calls no paid API.
"""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = API_DIR.parents[1]
REPORT_DIR = REPO_DIR / "docs" / "pilot"
sys.path.insert(0, str(API_DIR))

from app import pilot  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.migrations import apply_migrations  # noqa: E402

# Defaults of a new invite (F9 plan): 30 generations a day on the demo model,
# 3 weeks, and a fifth of the US$2 pilot cap per invite, so one pilot cannot
# use the budget of the other four.
DEFAULT_DAILY_QUOTA = 30
DEFAULT_COST_CAP_USD = 0.40
DEFAULT_VALID_DAYS = 21


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="create an invite and print its code once")
    create.add_argument("--label", required=True, help="a pseudonym such as pilot-1")
    create.add_argument("--daily-quota", type=int, default=DEFAULT_DAILY_QUOTA)
    create.add_argument("--cost-cap-usd", type=float, default=DEFAULT_COST_CAP_USD)
    create.add_argument("--valid-days", type=int, default=DEFAULT_VALID_DAYS)
    sub.add_parser("list", help="list invites with their spend (no codes)")
    report = sub.add_parser("report", help="aggregated pilot numbers, no text")
    report.add_argument("--write", action="store_true", help="save to docs/pilot/")
    args = parser.parse_args(argv)

    if not settings.database_url:
        print("DATABASE_URL is not set (apps/api/.env).", file=sys.stderr)
        return 2
    db = Database(settings.database_url)
    apply_migrations(db)
    with db.connect() as conn:
        pilot.purge_expired(conn)

    if args.command == "create":
        with db.connect() as conn:
            invite, code = pilot.create_invite(
                conn,
                label=args.label,
                daily_quota=args.daily_quota,
                cost_cap_usd=args.cost_cap_usd,
                valid_days=args.valid_days,
            )
        print(f"Invite {invite.label}: {invite.daily_quota} generations/24 h,")
        print(f"cap US${invite.cost_cap_usd:.2f}, valid until {invite.expires_at:%Y-%m-%d}.")
        print(f"Code (shown once, not stored): {code}")
        return 0

    if args.command == "list":
        with db.connect() as conn:
            rows = [(i, pilot.spend_of(conn, i.id)) for i in pilot.list_invites(conn)]
        total = rows[0][1].total_cost_usd if rows else 0.0
        print(f"Pilot spend: US${total:.4f} of US${settings.pilot_total_cost_cap_usd:.2f}")
        for invite, spend in rows:
            print(
                f"  {invite.label}: US${spend.invite_cost_usd:.4f} of US${invite.cost_cap_usd:.2f},"
                f" {spend.requests_24h}/{invite.daily_quota} in 24 h,"
                f" expires {invite.expires_at:%Y-%m-%d}"
            )
        return 0

    now = datetime.now(UTC)
    with db.connect() as conn:
        numbers = pilot.aggregate(conn, now)
    text = json.dumps(numbers, indent=2, ensure_ascii=False, default=str)
    print(text)
    if args.write:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        path = REPORT_DIR / f"pilot-metrics-{now:%Y-%m-%d}.json"
        path.write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {path.relative_to(REPO_DIR).as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
