import argparse

from app.daily_runner import run_daily_pipeline


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run AI Powered Content Concierge")

    # Keep positional arg for backward compatibility: `python main.py 72`
    parser.add_argument("hours", nargs="?", type=int, default=24, help="Lookback window in hours")

    # Also support explicit named flags for readability.
    parser.add_argument("--hours", dest="hours_flag", type=int, help="Lookback window in hours")

    args = parser.parse_args()
    if args.hours_flag is not None:
        args.hours = args.hours_flag

    if args.hours <= 0:
        parser.error("hours must be greater than 0")

    return args


def main(hours: int = 24) -> dict:
    return run_daily_pipeline(hours=hours)


if __name__ == "__main__":
    cli_args = parse_args()
    result = main(hours=cli_args.hours)
    raise SystemExit(0 if result.get("success") else 1)

