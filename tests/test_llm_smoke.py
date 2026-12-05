import pytest

from app.llm.fake import FakeProvider
from app.scripts import llm_smoke
from app.scripts.llm_smoke import SmokeExtraction, format_results, run_smoke
from tests.conftest import make_settings


async def test_smoke_runs_three_checks_and_reports_vector_length() -> None:
    """Protects the smoke contract; rejects skipping a check or not reporting the 768-dim vector."""
    fake = FakeProvider(
        responses=["OK"],
        structured_responses=[SmokeExtraction(grain="soja", tons=30)],
    )

    results = await run_smoke(fake)

    assert [(r.check, r.ok) for r in results] == [
        ("chat", True),
        ("structured", True),
        ("embed", True),
    ]
    assert results[2].detail == "dims=768"


async def test_smoke_output_never_prints_answers() -> None:
    """Protects against leaking content; rejects printing the model's answer or extracted values."""
    fake = FakeProvider(
        responses=["RESPUESTA-SECRETA"],
        structured_responses=[SmokeExtraction(grain="grano-secreto", tons=30)],
    )

    output = format_results(fake.name, await run_smoke(fake))

    assert "RESPUESTA-SECRETA" not in output
    assert "grano-secreto" not in output
    assert "fake-chat" in output


async def test_smoke_keeps_going_after_a_failed_check() -> None:
    """Protects diagnosis; rejects aborting on the first failure or hiding the error class."""
    fake = FakeProvider(responses=["OK"])  # no structured script -> that check fails

    results = await run_smoke(fake)

    assert [r.ok for r in results] == [True, False, True]
    assert results[1].detail == "FakeScriptExhaustedError"


def test_smoke_without_keys_exits_with_config_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Protects the no-key path; rejects a traceback or exit 0 when GEMINI_API_KEY is missing."""
    monkeypatch.setattr(llm_smoke, "get_settings", lambda: make_settings())

    assert llm_smoke.main() == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err
