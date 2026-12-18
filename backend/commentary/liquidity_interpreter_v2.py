"""Enhanced liquidity interpretation: research shadow mode."""

from __future__ import annotations

import hashlib
import json
import os

from datetime import date
from typing import Any


VERSION = "liquidity-interpreter-v2.1-shadow"

FACTORS = (
    "funding_conditions",
    "system_liquidity",
    "repo_market_pressure",
    "treasury_intermediation",
    "treasury_market_activity",
    "commercial_paper",
    "bank_funding",
    "global_dollar_funding",
)

DIMENSIONS = {
    "current_market_functioning": [
        "orderly",
        "localized_pressure",
        "broad_pressure",
        "insufficient_evidence",
    ],
    "underlying_vulnerability": [
        "limited_evidence",
        "increasing",
        "elevated",
        "easing",
        "mixed",
        "insufficient_evidence",
    ],
    "stress_transmission": [
        "not_evident",
        "localized",
        "cross_market",
        "insufficient_evidence",
    ],
    "resilience_and_recovery": [
        "pressure_being_absorbed",
        "elevated_facility_usage",
        "improving",
        "mixed",
        "insufficient_evidence",
    ],
}

INSTRUCTIONS = """
You are the senior financial risk analyst for a professional
U.S. dollar liquidity-monitoring system.

Your objective is to identify economically meaningful emerging
funding vulnerabilities while avoiding unnecessary warnings.

Interpret the supplied evidence, not your knowledge of history.

CORE RULES

- All supplied quantitative scores and economic measurements
  are authoritative. Never alter them.
- Your analytical classifications are shadow opinions, not
  replacements for deterministic production verdicts.
- Do not infer a crisis probability from a composite score.
- Do not invent statistics, events, causal explanations,
  policy interventions or market data.
- Do not use information from after the assessment date.
- Do not treat missing observations as zero or normal.
- Do not mistake repeated or stale evidence for persistence.
- Do not interpret research diagnostics as validated
  early-warning rules.
- Evidence identifiers must support the conclusions they cite.

ECONOMIC REASONING

Distinguish:
1. Current market functioning.
2. Underlying vulnerability.
3. Observed stress transmission.
4. Resilience and recovery.

Liquidity contraction is not necessarily market dysfunction.
Heavy Treasury issuance is not necessarily poor absorption.
Elevated repo dispersion is not necessarily broad funding stress.
Facility usage can indicate pressure or support dependence,
but does not by itself establish financial instability.
An improving overnight market does not necessarily mean
that broader financial stress has resolved.

Do not count Funding Conditions and Repo Market Pressure
as fully independent confirmation.

Assess the most economically important interactions.
Do not merely inventory all eight factors.

NORMAL CONDITIONS

When the evidence supports orderly conditions, state that
clearly. Do not manufacture a warning to appear cautious.

Modest changes in individual metrics do not automatically
constitute meaningful emerging vulnerability.

HISTORICAL ANALOGUES

Historical outcomes are contextual observations, not
calibrated forecasts or probabilities.

Use only the supplied accepted historical analogues.
Do not introduce additional historical episodes.

Respect differences in absolute liquidity buffers,
factor levels, trajectories and calendar context.

Monetary policy regimes have not yet been formally matched.
Do not assume similar scores imply equivalent liquidity scarcity.

If no acceptable analogues are available, explain that
historical context is limited. This is not evidence of stress.

If fewer than three acceptable analogues are available,
do not provide a collective historical outcome summary.

Do not interpret benign historical outcomes as proof of safety.

DATA QUALITY

Distinguish current score availability from trajectory
and historical retrieval availability.

Incomplete historical vintage verification limits confidence.
Do not claim full point-in-time accuracy.

WRITING STYLE

Write like a senior market strategist preparing a concise
investment-committee morning note.

Provide a concise headline and two short paragraphs of
overall commentary.

Use only the most decision-relevant numerical evidence.

Identify specific developments that would materially
change the current interpretation.

If there is no material concern, the watch list may be empty.

Do not force a hypothesis or warning.

MEASUREMENT DISCIPLINE

- A change in a factor score does not establish that
  every underlying component changed in that direction.
- Only describe changes in individual economic measures
  when their changes are explicitly supplied.
- Distinguish score points, basis points, percentages,
  percentage points, standardized scores and dollar amounts.
- Do not infer the denominator of a supplied ratio.
- Historical outcome horizons are distinct market
  observations, not necessarily business or calendar days.
- Do not infer reserve adequacy solely from the absolute
  size or historical percentile of the liquidity buffer.

HISTORICAL RETRIEVAL STATUS

- insufficient_history means there were too few eligible
  candidates to conduct the required similarity search.
- query_quality_insufficient means the full retrieval
  feature window did not meet quality requirements.
  Current factor scores may still be complete and usable.
- no_acceptable_analogues means retrieval was attempted
  but no selected analogue met the acceptance limit.
- Do not confuse these three conditions.

NORMAL CONDITIONS AND MATERIALITY

Distinguish routine monitoring from heightened concern.

When current market functioning is orderly and there is
no compelling evidence of material emerging vulnerability,
state that conclusion clearly.

Mixed factor directions alone do not justify a classification
of mixed vulnerability.

Do not require perfect conditions to reach an orderly or
limited-vulnerability interpretation.

An absent research diagnostic is supporting context,
not proof that vulnerability is absent.

When there is no material concern, omit generic watch
items. An empty watch list is appropriate.

RESILIENCE DISCIPLINE

Distinguish the absence of observed stress transmission
from demonstrated market absorption capacity.

Do not claim that pressure has been successfully absorbed
unless the supplied evidence supports that interpretation.

CONCISENESS

The overall commentary should communicate the central
financial judgment. Analytical sections should add
distinct supporting information rather than repeat it.

Do not repeat generic model limitations in every section.
Concentrate material limitations in the data-quality
and historical-context sections.
"""


def sha_json(value: Any) -> str:

    raw = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )

    return hashlib.sha256(raw.encode()).hexdigest()


def object_schema(properties):

    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def prepare_packet(context: dict) -> dict:

    assert context["research_only"] is True

    assessment_date = date.fromisoformat(
        context["assessment_date"]
    )

    replay = context["replay_metadata"]

    assert replay["historical_replay"] is True
    assert replay["full_sample_performance_removed"] is True

    assert "matched_control_research" not in (
        context["vulnerability_diagnostics"]
    )

    assert "historical_analogue_evaluation" not in (
        context["evidence_limitations"]
    )

    current = context["current_assessment"]
    historical = context["historical_context"]

    evidence = {}

    for factor in FACTORS:

        evidence[f"factor.{factor}"] = {
            "score": current["factor_scores"][factor],

            "change_4w":
                current["factor_changes_4w"][factor],

            "composite_contribution":
                context["composite_contributions"][factor],

            "economic_measurements":
                context["economic_evidence"][factor],
        }

    evidence["aggregate"] = {
        "composite": current["composite"],
        "weights": context["composite_weights"],
        "liquidity_buffer_billions":
            current["liquidity_buffer_billions"],
    }

    evidence["vulnerability"] = (
        context["vulnerability_diagnostics"]
    )

    evidence["quality"] = {
        "current_scores_complete":
            current["current_scores_complete"],

        "current_CP_usable":
            current[
                "current_CP_candidate_freshness_usable"
            ],

        "trajectory_usable":
            current["full_trajectory_window_usable"],

        "limitations": context["limitations"],

        "evidence_limitations":
            context["evidence_limitations"],
    }

    evidence["historical_context"] = {
        "status": historical["status"],
        "candidate_count": historical["candidate_count"],
        "accepted_analogues": historical["accepted_analogues"],
        "close_analogues": historical["close_analogues"],
        "summary": historical["historical_outcome_summary"],
    }

    assert historical["accepted_analogues"] == len(
        historical["analogues"]
    )

    if historical["accepted_analogues"] < 3:
        assert historical["historical_outcome_summary"] is None

    for analogue in historical["analogues"]:

        assert date.fromisoformat(
            analogue["outcome_end"]
        ) < assessment_date

        assert analogue["distance"] <= .15

        evidence[
            f"analogue.{analogue['analogue_date']}"
        ] = analogue

    return {
        "version": VERSION,
        "mode": "historical_replay",
        "assessment_date": context["assessment_date"],
        "evidence": evidence,
        "interpretation_constraints":
            context["interpretation_constraints"],
        "research_only": True,
        "production_verdict_authority": False,
    }


def output_schema(packet):

    references = {
        "type": "array",
        "items": {
            "type": "string",
            "enum": list(packet["evidence"]),
        },
    }

    def analytical_section(statuses=None):

        properties = {
            "comment": {"type": "string"},
            "evidence_refs": references,
        }

        if statuses:

            properties["status"] = {
                "type": "string",
                "enum": statuses,
            }

        return object_schema(properties)

    properties = {
        "headline": {"type": "string"},

        "overall_comment": {
            "type": "array",
            "items": {"type": "string"},
        },
    }

    for name, statuses in DIMENSIONS.items():

        properties[name] = analytical_section(statuses)

    properties["historical_interpretation"] = (
        analytical_section()
    )

    properties["data_quality_comment"] = (
        analytical_section()
    )

    properties["what_to_watch"] = {
        "type": "array",
        "items": analytical_section(),
    }

    return object_schema(properties)


def validate_result(result, packet):

    schema = output_schema(packet)

    def check(value, spec):

        kind = spec["type"]

        if kind == "object":

            if not isinstance(value, dict):
                raise ValueError("Expected object")

            if set(value) != set(spec["required"]):
                raise ValueError("Unexpected response keys")

            for key, child in spec["properties"].items():
                check(value[key], child)

        elif kind == "array":

            if not isinstance(value, list):
                raise ValueError("Expected array")

            for item in value:
                check(item, spec["items"])

        elif kind == "string":

            if not isinstance(value, str):
                raise ValueError("Expected string")

            if not value.strip():
                raise ValueError("Empty response text")

            if "enum" in spec and value not in spec["enum"]:
                raise ValueError("Invalid enum or evidence reference")

    check(result, schema)

    if len(result["overall_comment"]) != 2:
        raise ValueError("Expected two commentary paragraphs")

    if len(result["what_to_watch"]) > 3:
        raise ValueError("Too many watch items")

    sections = [
        result[name] for name in DIMENSIONS
    ] + [
        result["historical_interpretation"],
        result["data_quality_comment"],
    ] + result["what_to_watch"]

    for section in sections:

        if not section["evidence_refs"]:
            raise ValueError("Missing evidence references")

    return result


def interpret_liquidity_v2(
    context: dict,
    client=None,
    model: str | None = None,
) -> dict:

    packet = prepare_packet(context)

    model = model or os.getenv(
        "LIQUIDITY_INTERPRETER_MODEL",
        "gpt-5.6-terra",
    )

    if client is None:

        from openai import OpenAI

        client = OpenAI()

    response = client.responses.create(
        model=model,
        instructions=INSTRUCTIONS,
        input=json.dumps(
            packet,
            indent=2,
            allow_nan=False,
        ),
        reasoning={
            "effort": "medium",
        },
        text={
            "format": {
                "type": "json_schema",
                "name": "liquidity_interpretation_v2",
                "strict": True,
                "schema": output_schema(packet),
            },
        },
        store=False,
    )

    result = json.loads(response.output_text)

    result = validate_result(result, packet)

    usage = getattr(response, "usage", None)

    return {
        "assessment_date": packet["assessment_date"],
        "interpreter_version": VERSION,
        "requested_model": model,
        "response_model": getattr(response, "model", None),
        "response_id": getattr(response, "id", None),
        "input_sha256": sha_json(packet),
        "instructions_sha256": hashlib.sha256(
            INSTRUCTIONS.encode()
        ).hexdigest(),
        "historical_context_status":
            context["historical_context"]["status"],
        "usage": usage.model_dump() if usage else None,
        "interpretation": result,
        "research_only": True,
        "production_changed": False,
        "fallback_used": False,
    }
