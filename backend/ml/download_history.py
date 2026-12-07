"""
Download whole-market daily history from the command line (the same job the
Scanner tab's "Download history" button runs), e.g. to get an older, untouched
lockbox period:

    python -m ml.download_history 2025-01-01 2025-10-31

Takes about a minute per month. Intraday bars for scanner candidates are
downloaded later, automatically, the first time a period is used.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scanner import history  # noqa: E402


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    start, end = sys.argv[1], sys.argv[2]
    print(f"{len(history.missing_months(start, end))} month(s) to download")
    history._run_sync(start, end)
    st = history.status()
    if st["error"]:
        raise SystemExit(f"failed: {st['error']}")
    print("done; downloaded months:", ", ".join(m["month"] for m in st["months"]))


if __name__ == "__main__":
    main()
