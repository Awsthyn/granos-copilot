import json
import re
from pathlib import Path
from typing import Any

WORKFLOW = Path(__file__).resolve().parents[1] / "n8n" / "informe-diario.json"

SECRET_PATTERNS = (
    re.compile(r"\d{8,10}:[A-Za-z0-9_-]{30,}"),  # Telegram bot token
    re.compile(r"Bearer\s+\S", re.IGNORECASE),  # inline bearer token
    re.compile(r"AIza[0-9A-Za-z_-]{20,}"),  # Google API key
    re.compile(r"sk-ant-[0-9A-Za-z_-]{10,}"),  # Anthropic API key
    re.compile(r"postgres(?:ql)?://[^\s\"]+:[^\s\"]+@"),  # DB URL with password
)


def _workflow() -> dict[str, Any]:
    return json.loads(WORKFLOW.read_text(encoding="utf-8"))


def _node(workflow: dict[str, Any], name: str) -> dict[str, Any]:
    return next(n for n in workflow["nodes"] if n["name"] == name)


def test_exported_workflow_contains_no_secrets() -> None:
    """Protects credentials; rejects tokens, keys, DB passwords or credential ids in the export."""
    raw = WORKFLOW.read_text(encoding="utf-8")

    assert [p.pattern for p in SECRET_PATTERNS if p.search(raw)] == []
    assert all("credentials" not in node for node in _workflow()["nodes"])
    assert not re.search(r'"chatId":\s*"=?-?\d', raw)  # no real chat id, only placeholders


def test_schedule_runs_weekdays_at_730_buenos_aires() -> None:
    """Protects the delivery time; rejects a schedule off 7:30 Mon-Fri or in the server's zone."""
    workflow = _workflow()
    rule = _node(workflow, "Lunes a viernes 7:30")["parameters"]["rule"]["interval"][0]

    assert rule["expression"] == "30 7 * * 1-5"
    assert workflow["settings"]["timezone"] == "America/Argentina/Buenos_Aires"


def test_brief_request_uses_credential_timeout_and_retries() -> None:
    """Protects cold starts and auth; rejects no retries, short timeout or an inline token."""
    node = _node(_workflow(), "Pedir informe")

    assert node["parameters"]["url"].endswith("/brief/daily")
    assert node["parameters"]["authentication"] == "genericCredentialType"
    assert node["parameters"]["genericAuthType"] == "httpHeaderAuth"
    assert node["parameters"]["options"]["timeout"] == 90000
    assert (node["retryOnFail"], node["maxTries"]) == (True, 3)
    assert node["onError"] == "continueErrorOutput"


def test_fallback_and_error_paths_alert_the_operator() -> None:
    """Protects operator alerts; rejects a fallback or API failure that reaches nobody."""
    connections = _workflow()["connections"]

    ok_branch, error_branch = connections["Pedir informe"]["main"]
    assert {c["node"] for c in ok_branch} == {"Enviar informe", "¿Informe de respaldo?"}
    assert [c["node"] for c in error_branch] == ["Avisar error al operador"]
    assert (
        connections["¿Informe de respaldo?"]["main"][0][0]["node"] == "Avisar respaldo al operador"
    )
    assert connections["Error en el workflow"]["main"][0][0]["node"] == "Avisar falla al operador"
    assert "Probar a mano" in connections


def test_report_is_sent_as_markdown_v2() -> None:
    """Protects formatting; rejects sending the escaped text without parse_mode=MarkdownV2."""
    node = _node(_workflow(), "Enviar informe")

    assert node["parameters"]["text"] == "={{ $json.texto_telegram }}"
    assert node["parameters"]["additionalFields"]["parse_mode"] == "MarkdownV2"
