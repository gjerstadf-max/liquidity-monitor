import pytest

from sqlalchemy import create_engine

from backend.services.shadow_assessment_store import (
    initialize,
    save_run,
    claim_interpretation,
    get_interpretation,
    finish_interpretation,
)

DAY = "2026-12-21"
VERSION = "integrated-shadow-test"
RUN = "a" * 64
INPUT = "b" * 64


@pytest.fixture
def engine(tmp_path):

    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}"
    )

    initialize(engine)

    yield engine

    engine.dispose()


def payload(complete=True):

    return {
        "generated_at": "2026-12-21T19:00:00Z",
        "collection_complete": complete,
        "assessment": {
            "assessment_date": DAY,
            "version": VERSION,
            "score": 16.15 if complete else None,
            "coverage": 1.0 if complete else 0.8,
            "complete": complete,
        },
    }


def claim(engine):

    return claim_interpretation(
        engine, DAY, VERSION,
        RUN, INPUT, {"evidence": []},
    )


def test_save_run(engine):

    assert save_run(engine, RUN, payload())
    assert not save_run(engine, RUN, payload())


def test_fingerprint_conflict(engine):

    save_run(engine, RUN, payload())

    changed = payload()
    changed["assessment"]["score"] = 20

    with pytest.raises(RuntimeError):
        save_run(engine, RUN, changed)


def test_duplicate_claim(engine):

    save_run(engine, RUN, payload())

    assert claim(engine)
    assert not claim(engine)


def test_incomplete_assessment(engine):

    save_run(engine, RUN, payload(False))

    with pytest.raises(RuntimeError):
        claim(engine)


def test_complete_interpretation(engine):

    save_run(engine, RUN, payload())

    assert claim(engine)

    finish_interpretation(
        engine, DAY, VERSION, INPUT,
        response={"headline": "Orderly"},
    )

    stored = get_interpretation(
        engine, DAY, VERSION
    )

    assert stored["status"] == "complete"
    assert not claim(engine)


def test_failed_interpretation(engine):

    save_run(engine, RUN, payload())

    assert claim(engine)

    finish_interpretation(
        engine, DAY, VERSION, INPUT,
        error="TimeoutError",
    )

    stored = get_interpretation(
        engine, DAY, VERSION
    )

    assert stored["status"] == "failed"
    assert not claim(engine)


def test_invalid_state_transition(engine):

    save_run(engine, RUN, payload())

    assert claim(engine)

    finish_interpretation(
        engine, DAY, VERSION, INPUT,
        response={"headline": "Orderly"},
    )

    with pytest.raises(RuntimeError):

        finish_interpretation(
            engine, DAY, VERSION, INPUT,
            response={"headline": "Overwrite"},
        )


def test_second_run_same_assessment(engine):

    save_run(engine, RUN, payload())

    assert claim(engine)

    second_run = "c" * 64

    save_run(engine, second_run, payload())

    assert not claim_interpretation(
        engine, DAY, VERSION,
        second_run, "d" * 64,
        {"evidence": ["new"]},
    )
