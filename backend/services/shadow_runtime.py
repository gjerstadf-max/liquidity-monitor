"""Database selection and durable evidence for shadow runs."""

import os
import json
import gzip
import base64
import hashlib

from datetime import timedelta
from pathlib import Path

from sqlalchemy import text


def cloud_mode():
    return os.environ.get("LIQUIDITY_SHADOW_CLOUD") == "1"


def configured_engine():

    if cloud_mode():

        required = (
            "INSTANCE_UNIX_SOCKET",
            "DB_USER",
            "DB_NAME",
            "DB_PASS",
        )

        missing = [
            name for name in required
            if not os.environ.get(name)
        ]

        if missing:
            raise RuntimeError(
                f"Missing cloud configuration: {missing}"
            )

    else:

        db = Path("data/liquidity.db").resolve()

        if not db.is_file():
            raise RuntimeError("Local database missing")

        os.environ["INSTANCE_UNIX_SOCKET"] = ""
        os.environ["DATABASE_URL"] = f"sqlite:///{db}"

    from backend.database.connection import engine

    if cloud_mode():

        if engine.url.get_backend_name() != "postgresql":
            raise RuntimeError(
                "Cloud shadow runner requires PostgreSQL"
            )

    else:

        if engine.url.get_backend_name() != "sqlite":
            raise RuntimeError("Expected local SQLite")

        if Path(engine.url.database).resolve() != db:
            raise RuntimeError("Unexpected local database")

    return engine


def archive_bytes(raw):

    compressed = gzip.compress(raw, mtime=0)

    return {
        "encoding": "gzip+base64",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "original_bytes": len(raw),
        "compressed_bytes": len(compressed),
        "content": base64.b64encode(
            compressed
        ).decode("ascii"),
    }


def restore_archive(archive):

    if archive["encoding"] != "gzip+base64":
        raise ValueError("Unsupported archive encoding")

    raw = gzip.decompress(
        base64.b64decode(
            archive["content"],
            validate=True,
        )
    )

    if hashlib.sha256(raw).hexdigest() != archive["sha256"]:
        raise RuntimeError("Archive fingerprint mismatch")

    if len(raw) != archive["original_bytes"]:
        raise RuntimeError("Archive length mismatch")

    return raw


def capture_observations(session, assessment):
    """Preserve stored observations from the scoring transaction."""

    ordinary = session.execute(
        text("""
            SELECT i.symbol,
                   o.observation_date,
                   o.value,
                   o.retrieved_at
            FROM observations o
            JOIN indicators i
                ON i.id = o.indicator_id
            WHERE o.observation_date <= :assessment
            ORDER BY i.symbol, o.observation_date
        """),
        {"assessment": assessment},
    ).mappings()

    ordinary = [dict(row) for row in ordinary]

    vintage = assessment - timedelta(days=1)

    exact = session.execute(
        text("""
            SELECT i.symbol,
                   o.observation_date,
                   o.vintage_date,
                   o.value,
                   o.retrieved_at
            FROM observation_vintages o
            JOIN indicators i
                ON i.id = o.indicator_id
            WHERE o.vintage_date = :vintage
            ORDER BY i.symbol, o.observation_date
        """),
        {"vintage": vintage},
    ).mappings()

    exact = [dict(row) for row in exact]

    raw = json.dumps(
        {
            "assessment_date": str(assessment),
            "vintage_date": str(vintage),
            "ordinary_observations": ordinary,
            "exact_vintage_observations": exact,
        },
        default=str,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")

    return {
        "ordinary_count": len(ordinary),
        "exact_vintage_count": len(exact),
        "archive": archive_bytes(raw),
    }
