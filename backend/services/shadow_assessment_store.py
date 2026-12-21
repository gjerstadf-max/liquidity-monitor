"""Persistent shadow assessments and AI execution tracking."""

import json

from datetime import datetime, timezone

from sqlalchemy import (
    MetaData, Table, Column, String, Text,
    Float, Boolean, select, insert, update, and_,
)
from sqlalchemy.exc import IntegrityError

metadata = MetaData()

runs = Table(
    "liquidity_shadow_runs",
    metadata,

    Column("run_sha256", String(64), primary_key=True),
    Column("assessment_date", String(10), nullable=False, index=True),
    Column("model_version", String(100), nullable=False),
    Column("generated_at", String(40), nullable=False),
    Column("score", Float, nullable=True),
    Column("coverage", Float, nullable=False),
    Column("complete", Boolean, nullable=False),
    Column("payload_json", Text, nullable=False),
)

interpretations = Table(
    "liquidity_shadow_interpretations",
    metadata,

    Column("assessment_date", String(10), primary_key=True),
    Column("model_version", String(100), primary_key=True),
    Column("run_sha256", String(64), nullable=False),
    Column("input_sha256", String(64), nullable=False),
    Column("status", String(30), nullable=False),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
    Column("input_json", Text, nullable=False),
    Column("response_json", Text, nullable=True),
    Column("error", Text, nullable=True),
)


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(
        value, sort_keys=True,
        allow_nan=False,
    )


def initialize(engine):
    metadata.create_all(engine)


def save_run(engine, fingerprint, payload):

    assessment = payload["assessment"]

    values = {
        "run_sha256": fingerprint,
        "assessment_date": assessment["assessment_date"],
        "model_version": assessment["version"],
        "generated_at": payload["generated_at"],
        "score": assessment["score"],
        "coverage": assessment["coverage"],
        "complete": bool(
            assessment["complete"]
            and payload["collection_complete"]
        ),
        "payload_json": encode(payload),
    }

    try:

        with engine.begin() as con:
            con.execute(insert(runs).values(**values))

        return True

    except IntegrityError:

        with engine.connect() as con:

            existing = con.execute(
                select(runs).where(
                    runs.c.run_sha256 == fingerprint
                )
            ).mappings().one_or_none()

        if existing is None:
            raise

        if existing["payload_json"] != values["payload_json"]:
            raise RuntimeError("Run fingerprint conflict")

        return False


def claim_interpretation(
    engine, assessment_date, model_version,
    run_sha256, input_sha256, evidence,
):

    try:

        with engine.begin() as con:

            run = con.execute(
                select(runs).where(
                    runs.c.run_sha256 == run_sha256
                )
            ).mappings().one()

            if not run["complete"]:
                raise RuntimeError("Incomplete quantitative run")

            if (
                run["assessment_date"] != assessment_date
                or run["model_version"] != model_version
            ):
                raise RuntimeError("Assessment identity mismatch")

            con.execute(
                insert(interpretations).values(
                    assessment_date=assessment_date,
                    model_version=model_version,
                    run_sha256=run_sha256,
                    input_sha256=input_sha256,
                    status="claimed",
                    created_at=now(),
                    updated_at=now(),
                    input_json=encode(evidence),
                )
            )

        return True

    except IntegrityError:

        existing = get_interpretation(
            engine, assessment_date, model_version
        )

        if existing is None:
            raise

        return False


def get_interpretation(engine, assessment_date, model_version):

    with engine.connect() as con:

        row = con.execute(
            select(interpretations).where(and_(
                interpretations.c.assessment_date == assessment_date,
                interpretations.c.model_version == model_version,
            ))
        ).mappings().one_or_none()

    return dict(row) if row is not None else None


def finish_interpretation(
    engine, assessment_date, model_version,
    input_sha256, response=None, error=None,
):

    if (response is None) == (error is None):
        raise ValueError("Supply exactly one outcome")

    with engine.begin() as con:

        result = con.execute(
            update(interpretations).where(and_(
                interpretations.c.assessment_date == assessment_date,
                interpretations.c.model_version == model_version,
                interpretations.c.input_sha256 == input_sha256,
                interpretations.c.status == "claimed",
            )).values(
                status="complete" if error is None else "failed",
                response_json=(
                    encode(response) if response is not None else None
                ),
                error=error,
                updated_at=now(),
            )
        )

        if result.rowcount != 1:
            raise RuntimeError("Invalid interpretation state transition")


def previous_runs(engine, assessment_date, model_version):
    """Return earlier stored runs in deterministic chronological order."""

    with engine.connect() as con:

        rows = con.execute(
            select(runs).where(and_(
                runs.c.assessment_date < assessment_date,
                runs.c.model_version == model_version,
            )).order_by(
                runs.c.assessment_date,
                runs.c.generated_at,
                runs.c.run_sha256,
            )
        ).mappings().all()

    return [
        {
            **dict(row),
            "payload": json.loads(row["payload_json"]),
        }
        for row in rows
    ]


def latest_published_assessment(engine):
    """Retrieve the latest completed, matched shadow assessment."""

    from sqlalchemy import inspect

    with engine.connect() as con:

        inspector = inspect(con)

        if not all(
            inspector.has_table(name)
            for name in (
                runs.name,
                interpretations.name,
            )
        ):
            return {
                "available": False,
                "reason": "shadow_storage_not_initialized",
            }

        statement = (
            select(
                runs.c.run_sha256,
                runs.c.payload_json,
                interpretations.c.response_json,
                interpretations.c.input_sha256,
                interpretations.c.updated_at,
            )
            .select_from(
                runs.join(
                    interpretations,
                    and_(
                        runs.c.run_sha256 ==
                        interpretations.c.run_sha256,

                        runs.c.assessment_date ==
                        interpretations.c.assessment_date,

                        runs.c.model_version ==
                        interpretations.c.model_version,
                    ),
                )
            )
            .where(
                runs.c.complete.is_(True),
                interpretations.c.status == "complete",
            )
            .order_by(
                runs.c.assessment_date.desc(),
                interpretations.c.updated_at.desc(),
                runs.c.run_sha256,
            )
            .limit(1)
        )

        row = con.execute(
            statement
        ).mappings().one_or_none()

        latest = con.execute(
            select(runs.c.assessment_date)
            .order_by(runs.c.assessment_date.desc())
            .limit(1)
        ).scalar_one_or_none()

    if row is None:
        return {
            "available": False,
            "reason": "no_completed_shadow_interpretation",
            "latest_attempt_date": latest,
        }

    payload = json.loads(row["payload_json"])
    response = json.loads(row["response_json"])

    assessment = payload["assessment"]

    return {
        "available": True,
        "mode": "shadow",
        "research_only": True,
        "production_changed": False,
        "assessment_date": assessment["assessment_date"],
        "model_version": assessment["version"],
        "generated_at": payload["generated_at"],
        "interpretation_updated_at": row["updated_at"],
        "run_sha256": row["run_sha256"],
        "input_sha256": row["input_sha256"],
        "latest_attempt_date": latest,
        "newer_assessment_pending": (
            latest > assessment["assessment_date"]
        ),
        "assessment_is_reconstructed": payload[
            "assessment_is_reconstructed"
        ],
        "score": assessment["score"],
        "coverage": assessment["coverage"],
        "factors": assessment["factors"],
        "interpretation": response["interpretation"],
    }
