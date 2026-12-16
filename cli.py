from __future__ import annotations

import argparse
import getpass
import json
import os
from datetime import date
from pathlib import Path

from shk_client import SHKClient, SHKError


def iso_date(value: str) -> str:
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a valid ISO date (YYYY-MM-DD)."
        ) from exc
    return value


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Authenticate to Södra Hallands Kraft Mina Sidor and fetch consumption data."
    )
    parser.add_argument(
        "--payload",
        required=True,
        help="JSON file containing the exact GetConsumption request body copied from Firefox.",
    )
    parser.add_argument(
        "--start",
        type=iso_date,
        help="Override StartDate, e.g. 2026-08-01.",
    )
    parser.add_argument(
        "--end",
        type=iso_date,
        help="Override EndDate and DateInterval, e.g. 2026-08-03.",
    )
    parser.add_argument(
        "--output",
        help="Write the result to this JSON/text file instead of only printing it.",
    )
    args = parser.parse_args()

    user = os.getenv("SHK_USER") or input("SHK customer number/user: ").strip()
    password = os.getenv("SHK_PASSWORD") or getpass.getpass("SHK password: ")
    captcha = os.getenv("SHK_CAPTCHA", "")

    client = SHKClient()

    try:
        login_result = client.authenticate(user, password, captcha)
        print(f"Authenticated. Session contains {len(client.session.cookies)} cookie(s).")

        result = client.get_consumption_from_file(
            args.payload,
            start_date=args.start,
            end_date=args.end,
        )
    except SHKError as exc:
        print(f"SHK error: {exc}")
        return 2
    except Exception as exc:
        print(f"Request failed: {exc}")
        return 1

    if isinstance(result, (dict, list)):
        text = json.dumps(result, indent=2, ensure_ascii=False)
    else:
        text = str(result)

    print(text)

    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
        print(f"\nSaved to {args.output}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
