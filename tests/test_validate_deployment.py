import argparse
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def validator() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "validate_deployment", ROOT / "scripts" / "validate_deployment.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("apply", [False, True])
def test_ordered_validation_uses_explicit_target_and_requires_live_passes(
    validator: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, apply: bool
) -> None:
    monkeypatch.setenv("SERVICENOW_URL", "https://example.invalid")
    monkeypatch.setenv("SERVICENOW_CLIENT_ID", "mock-client")
    monkeypatch.setenv("SERVICENOW_MODE", "live")
    monkeypatch.setenv("ENABLE_ESCALATION_MODEL", "false")
    monkeypatch.setenv("TRIAGE_MODEL_DEPLOYMENT", "triage-model")
    monkeypatch.setenv("FOUNDRY_DEPLOYMENT_SKU", "GlobalStandard")
    models = tmp_path / "models.json"
    model = {
        "deployment": "triage-model",
        "name": "sample-gpt",
        "version": "2026-01-01",
        "sku": "GlobalStandard",
        "capacity": 1,
    }
    models.write_text(json.dumps([model]), encoding="utf-8")
    sub = "00000000-0000-0000-0000-000000000001"
    endpoints = {
        "FOUNDRY_PROJECT_ENDPOINT": "https://project.example.invalid",
        "SEARCH_ENDPOINT": "https://search.example.invalid",
        "KEY_VAULT_URL": "https://vault.example.invalid",
    }
    calls = []

    def run(command: list[str], env: dict[str, str] | None = None) -> str:
        calls.append(command[0:3])
        if command[0:3] == ["az", "group", "show"]:
            assert sub in command
            return '{"location":"eastus2"}'
        if command[0:3] == ["az", "account", "list-locations"]:
            return '[{"name":"eastus2"}]'
        if command[0:3] == ["az", "cognitiveservices", "model"]:
            return json.dumps(
                [
                    {
                        "model": {
                            "format": "OpenAI",
                            "name": model["name"],
                            "version": model["version"],
                        },
                        "skus": [{"name": model["sku"]}],
                    }
                ]
            )
        if command[0:3] == ["az", "bicep", "build-params"]:
            Path(command[-1]).write_text('{"parameters":{}}', encoding="utf-8")
        if "what-if" in command:
            assert sub in command and "approved-test-rg" in command
            params = json.loads((tmp_path / "parameters.json").read_text())["parameters"]
            assert params["modelDeployments"]["value"] == [model]
            return '{"status":"Succeeded","changes":[]}'
        if "get-values" in command:
            return json.dumps(endpoints | {"AZURE_RESOURCE_GROUP": "approved-test-rg"})
        if command[0:4] == ["az", "deployment", "group", "show"]:
            assert sub in command and "approved-test-rg" in command
            return '"Succeeded"'
        if "-m" in command:
            assert env is not None and env["RUN_MODE"] == "shadow" and env["RUN_LIVE_TESTS"] == "1"
            assert all(env[key] == url for key, url in endpoints.items())
            output = next(v for v in command if v.startswith("--junitxml=")).split("=", 1)[1]
            Path(output).write_text("<testsuite><testcase/></testsuite>", encoding="utf-8")
        return ""

    monkeypatch.setattr(validator, "run", run)
    args = argparse.Namespace(
        subscription=sub,
        resource_group="approved-test-rg",
        profile="dev",
        location=None,
        models=models,
        secondary_region="",
        log_replica_region="",
        registry_replica_region="",
        apply=apply,
        bootstrap=apply,
        what_if_report=tmp_path / "what-if.json",
    )
    report = dict.fromkeys(validator.CHECKS, "NOT RUN")
    assert validator.validate(args, report, tmp_path) is apply
    assert list(report.values()) == (["PASS"] * 7 if apply else ["PASS"] * 2 + ["NOT RUN"] * 5)
    assert calls[:5] == [
        ["az", "group", "show"],
        ["az", "account", "list-locations"],
        ["az", "cognitiveservices", "model"],
        ["az", "bicep", "build-params"],
        ["az", "deployment", "group"],
    ]
    assert (["azd", "env", "new"] in calls) is apply
    assert json.loads(args.what_if_report.read_text()) == {"status": "Succeeded", "changes": []}


def test_rejects_unsuccessful_preview_and_skipped_live_test(
    validator: ModuleType, tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="successful result"):
        validator.check_preview({"status": "Failed"})
    with pytest.raises(ValueError, match="deletion"):
        validator.check_preview({"status": "Succeeded", "changes": [{"changeType": "Delete"}]})
    result = tmp_path / "live.xml"
    result.write_text("<testsuite><testcase><skipped/></testcase></testsuite>", encoding="utf-8")
    with pytest.raises(ValueError, match="completed live test"):
        validator.require_pass(result)
