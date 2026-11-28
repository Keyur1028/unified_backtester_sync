"""Test the configured assistant without printing credentials or provider error payloads."""

from pathlib import Path

from dotenv import load_dotenv

import assistant
from gemini_provider import MODEL, describe_failure


def main():
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    if not assistant.enabled():
        print("Set GEMINI_API_KEY in backend/.env before running this check.")
        return 1
    try:
        assistant.draft("Rank NIFTY 50 stocks by their 20-day momentum.")
    except Exception as error:
        failure = describe_failure(error)
        print(f"{failure.kind} {failure.message}")
        return 1

    print(f"Gemini connection verified. {MODEL} generated a valid backtester expression.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
