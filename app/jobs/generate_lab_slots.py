"""Create the laboratory appointment times of the next days, so laboratory booking does not stop when the existing times pass.

    python -m app.jobs.generate_lab_slots --days 30            (run it from the backend folder; schedule it daily)

It uses the database login in .env, only adds missing future times, and can be run any number of times. A laboratory without
weekly hours (booking_ai.lab_working_hours) gets none; that is reported.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def main(argv: list[str] | None = None) -> int:
    from dotenv import load_dotenv

    load_dotenv()

    from sqlalchemy import select

    from app.db.session import SessionLocal
    from app.models.provider import Provider
    from app.services.lab_slot_generation_service import generate_lab_range

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=30, choices=range(1, 91), metavar="1..90")
    args = parser.parse_args(argv)

    with SessionLocal() as session:
        labs = [(p.id, p.name, p.timezone) for p in session.execute(select(Provider).where(
            Provider.org_type == "diagnostic_lab", Provider.is_active == True,  # noqa: E712
            Provider.verification_status == "verified").order_by(Provider.id)).scalars().all()]

    problems = 0
    for provider_id, name, timezone in labs:
        today = datetime.now(ZoneInfo(timezone or "Africa/Cairo")).date()
        with SessionLocal() as session:
            result = generate_lab_range(session, provider_id=provider_id, provider_timezone=timezone,
                                        date_from=today + timedelta(days=1), date_to=today + timedelta(days=args.days))
        print(f"{name}: branches {result.branches}, times added {result.created}, already there {result.existing}, "
              f"days skipped {len(result.skipped_dates)}")
        for line in result.skipped_dates[:5]:
            print(f"    skipped {line}")
        if not result.created and not result.existing:
            print("    no times at all: check that this laboratory has weekly working hours")
        problems += len(result.skipped_dates)
    print(f"laboratories: {len(labs)}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
