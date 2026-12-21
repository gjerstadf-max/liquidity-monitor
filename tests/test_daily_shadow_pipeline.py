import hashlib

import pytest

from scripts import daily_shadow_pipeline as pipeline


def test_reuse_existing_run(tmp_path, monkeypatch):

    source = tmp_path / "assessment.json"
    source.write_text("{}")

    calls = []

    def fake_run(module, arguments):

        calls.append((module, arguments))
        return 0

    monkeypatch.setattr(pipeline, "run", fake_run)

    result = pipeline.main([
        "--existing-run", str(source),
        "--expected-sha",
        hashlib.sha256(source.read_bytes()).hexdigest(),
        "--call",
    ])

    assert result == 0
    assert len(calls) == 1
    assert calls[0][0] == "scripts.daily_shadow_interpretation"
    assert "--call" in calls[0][1]


def test_reject_modified_evidence(tmp_path, monkeypatch):

    source = tmp_path / "assessment.json"
    source.write_text("{}")

    def forbidden(*args):
        pytest.fail("Modified evidence reached execution")

    monkeypatch.setattr(pipeline, "run", forbidden)

    with pytest.raises(RuntimeError):

        pipeline.main([
            "--existing-run", str(source),
            "--expected-sha", "0" * 64,
            "--call",
        ])


@pytest.mark.parametrize("collection_status", [0, 2])
def test_collection_controls_ai(
    tmp_path, monkeypatch, collection_status
):

    monkeypatch.chdir(tmp_path)
    (tmp_path / "reports").mkdir()

    baseline = tmp_path / "auctions.json"
    baseline.write_text("{}")

    calls = []

    def fake_run(module, arguments):

        calls.append((module, arguments))

        if module == "scripts.daily_shadow_refresh":

            output = arguments[
                arguments.index("--output") + 1
            ]

            from pathlib import Path

            Path(output).write_text("{}")

            return collection_status

        return 0

    monkeypatch.setattr(pipeline, "run", fake_run)

    result = pipeline.main([
        "--baseline-auctions", str(baseline),
        "--call",
    ])

    assert result == collection_status
    assert len(calls) == 2

    interpretation_args = calls[1][1]

    assert (
        "--call" in interpretation_args
    ) == (collection_status == 0)
