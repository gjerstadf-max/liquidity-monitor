"""Targeted ALFRED publication timing research."""

import os
import json
import time
import hashlib
import httpx

from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from dotenv import dotenv_values

key = os.environ.get("FRED_API_KEY")

if not key:
    for path in [
        Path(".env"),
        Path.home() / "liquidity-monitor" / ".env",
    ]:
        if path.exists():
            key = dotenv_values(path).get("FRED_API_KEY")
            if key:
                break

assert key, "Missing FRED API key"

cases = [
    ("2022-05-11", "2022-05-13"),
    ("2022-06-08", "2022-06-10"),
    ("2022-07-06", "2022-07-08"),
    ("2025-01-08", "2025-01-10"),
]

series = {
    "AA": "RIFSPPNAAD30NB",
    "A2P2": "RIFSPPNA2P2D30NB",
}

evidence = []

with httpx.Client(timeout=60) as client:

    for observation, assessment in cases:

        print("\nObservation:", observation)
        print("Assessment:", assessment)

        day = date.fromisoformat(observation)
        end = date.fromisoformat(assessment) + timedelta(days=4)

        first_common = None

        while day <= end:

            values = {}

            for label, sid in series.items():

                time.sleep(0.65)

                try:
                    response = client.get(
                        "https://api.stlouisfed.org/fred/series/observations",
                        params={
                            "api_key": key,
                            "file_type": "json",
                            "series_id": sid,
                            "observation_start": observation,
                            "observation_end": observation,
                            "realtime_start": str(day),
                            "realtime_end": str(day),
                        },
                    )
                except httpx.RequestError:
                    raise RuntimeError(
                        "FRED request failed"
                    ) from None

                if response.status_code != 200:
                    raise RuntimeError(
                        f"FRED HTTP {response.status_code}"
                    )

                payload = response.json()

                rows = payload["observations"]

                assert len(rows) <= 1

                value = rows[0]["value"] if rows else None

                values[label] = (
                    None if value in (None, ".")
                    else value
                )

                evidence.append({
                    "series": sid,
                    "observation_date": observation,
                    "vintage_date": str(day),
                    "payload": payload,
                })

            print(day, values)

            if all(v is not None for v in values.values()):
                if first_common is None:
                    first_common = day

            day += timedelta(days=1)

        print("First common numeric vintage in query:",
              first_common)

stamp = datetime.now(timezone.utc).strftime(
    "%Y%m%dT%H%M%SZ"
)

out = Path(
    f"data/cp_publication_exceptions_{stamp}.json"
)

out.write_text(json.dumps(evidence, indent=2))

print("\nEvidence:", out)
print("SHA256:", hashlib.sha256(
    out.read_bytes()
).hexdigest())

print("Database writes: NONE")
print("Production changes: NONE")
