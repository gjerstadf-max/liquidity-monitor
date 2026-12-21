"""Execute the integrated daily liquidity shadow pipeline."""

import argparse
import hashlib
import subprocess
import sys

from datetime import datetime, timezone
from pathlib import Path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(module, arguments):

    command = [
        sys.executable,
        "-u",
        "-m",
        module,
        *arguments,
    ]

    return subprocess.run(command).returncode


def main(argv=None):

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--baseline-auctions",
        type=Path,
    )

    parser.add_argument(
        "--skip-market-refresh",
        action="store_true",
    )

    parser.add_argument(
        "--existing-run",
        type=Path,
    )

    parser.add_argument("--expected-sha")

    parser.add_argument(
        "--call",
        action="store_true",
    )

    args = parser.parse_args(argv)

    print("=== DAILY LIQUIDITY SHADOW PIPELINE ===")

    collection_status = 0

    if args.existing_run:

        output = args.existing_run

        if not output.is_file():
            parser.error("Existing assessment not found")

        if not args.expected_sha:
            parser.error("Existing assessment requires --expected-sha")

        if sha(output) != args.expected_sha:
            raise RuntimeError("Existing assessment fingerprint mismatch")

        print("Reusing verified quantitative assessment.")

    else:

        if not args.baseline_auctions:
            parser.error("Baseline auction evidence required")

        if not args.baseline_auctions.is_file():
            parser.error("Baseline auction evidence not found")

        stamp = datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%S%fZ"
        )

        output = Path(
            f"reports/liquidity_pipeline_{stamp}.json"
        )

        arguments = [
            "--baseline-auctions",
            str(args.baseline_auctions),
            "--output",
            str(output),
        ]

        if args.skip_market_refresh:
            arguments.append("--skip-market-refresh")

        collection_status = run(
            "scripts.daily_shadow_refresh",
            arguments,
        )

        if not output.exists():

            print("No quantitative assessment produced.")
            return collection_status

    fingerprint = sha(output)

    print("\n=== ASSESSMENT STORAGE AND INTERPRETATION ===")

    arguments = [
        str(output),
        "--expected-sha",
        fingerprint,
    ]

    # Never authorize AI after an unsuccessful collection.

    if args.call and collection_status == 0:
        arguments.append("--call")

    interpretation_status = run(
        "scripts.daily_shadow_interpretation",
        arguments,
    )

    status = collection_status or interpretation_status

    print("\n=== PIPELINE SUMMARY ===")
    print("Assessment evidence:", output)
    print("SHA256:", fingerprint)
    print("Collection exit code:", collection_status)
    print("Interpretation exit code:", interpretation_status)

    if status == 0:
        print("DAILY PIPELINE: PASS")
    else:
        print("DAILY PIPELINE: INCOMPLETE")

    return status


if __name__ == "__main__":
    raise SystemExit(main())
