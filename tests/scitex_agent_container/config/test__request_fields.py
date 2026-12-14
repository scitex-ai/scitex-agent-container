"""provider.omit_request_fields: declared-unsupported fields never reach the wire."""

import pytest

from scitex_agent_container.config._engine_entry_validation import (
    validate_engine_entry,
)
from scitex_agent_container.config._hermes_config import compile_hermes_config
from scitex_agent_container.config._launch_plan import compile_launch_plan
from scitex_agent_container.config._provider_parse import parse_provider_value
from scitex_agent_container.config._provider_validation import validate_provider
from scitex_agent_container.config._request_fields import (
    omit_request_fields_errors,
    parse_omit_request_fields,
)
from scitex_agent_container.runtimes._hermes_failover import _merge_model_overrides


def _spec(*, omit=None, effort=None, protocol="openai-chat-completions") -> dict:
    suffix = (
        "/chat/completions" if protocol == "openai-chat-completions" else "/responses"
    )
    endpoint = {
        "url": "http://gateway/v1" + suffix,
        "auth": {"kind": "bearer", "env": "SERVE_KEY"},
    }
    if omit is not None:
        endpoint["omit_request_fields"] = omit
    engine = {"model": "served-model", "endpoints": {protocol: endpoint}}
    if effort is not None:
        engine["parameters"] = {"reasoning_effort": effort}
    return {
        "harness": "hermes",
        "launch_mode": "headless",
        "container": {"backend": "apptainer"},
        "engine": "served",
        "available_engines": {"served": engine},
    }


def _render(spec: dict) -> dict:
    return compile_hermes_config(
        compile_launch_plan(spec, agent_name="omit-probe"), workdir="/work"
    )


def _block(**extra) -> dict:
    return {"base_url": "http://gateway/v1", "auth_token_env": "SERVE_KEY", **extra}


def test_known_field_parses_to_a_tuple():
    # Arrange
    raw = ["reasoning_effort"]
    # Act
    parsed = parse_omit_request_fields(raw, "p")
    # Assert
    assert parsed == ("reasoning_effort",)


@pytest.mark.parametrize(
    "raw",
    [
        ["temperature"],
        "reasoning_effort",
        ["reasoning_effort", "reasoning_effort"],
        [""],
    ],
)
def test_unknown_or_malformed_fields_are_load_errors(raw):
    # Arrange
    path = "spec.x.omit_request_fields"
    # Act
    errors = omit_request_fields_errors(raw, path)
    # Assert
    assert errors and all(path in e for e in errors)


def test_launch_plan_refuses_unknown_field():
    # Arrange
    spec = _spec(omit=["top_p"])
    # Act
    # Assert
    with pytest.raises(ValueError, match="not a request field SAC can omit"):
        compile_launch_plan(spec, agent_name="omit-probe")


def test_omitted_reasoning_effort_renders_capability_override():
    # Arrange
    spec = _spec(omit=["reasoning_effort"])
    # Act
    result = _render(spec)
    # Assert
    assert result["model_overrides"] == {
        "custom": {"served-model": {"supports_reasoning": False}}
    }


def test_omitted_reasoning_effort_leaves_no_effort_in_agent_or_judge():
    # Arrange
    spec = _spec(omit=["reasoning_effort"])
    # Act
    result = _render(spec)
    # Assert
    assert "reasoning_effort" not in result["agent"] and (
        "reasoning_effort" not in result["auxiliary"]["goal_judge"]
    )


def test_without_omission_the_profile_keeps_its_effort_defaults():
    # Arrange
    spec = _spec()
    # Act
    result = _render(spec)
    # Assert
    assert "model_overrides" not in result and (
        result["auxiliary"]["goal_judge"]["reasoning_effort"] == "xhigh"
    )


def test_configured_effort_contradicting_omission_is_refused():
    # Arrange
    spec = _spec(omit=["reasoning_effort"], effort="low")
    # Act
    # Assert
    with pytest.raises(ValueError, match="contradicts"):
        compile_launch_plan(spec, agent_name="omit-probe")


def test_responses_endpoint_omission_is_refused_not_faked():
    # Arrange
    spec = _spec(omit=["reasoning_effort"], protocol="openai-responses")
    # Act
    # Assert
    with pytest.raises(ValueError, match="openai-chat-completions"):
        _render(spec)


def test_provider_block_with_known_field_validates_clean():
    # Arrange
    block = _block(omit_request_fields=["reasoning_effort"])
    # Act
    errors = validate_provider(block)
    # Assert
    assert errors == []


def test_provider_block_parses_the_field():
    # Arrange
    block = _block(omit_request_fields=["reasoning_effort"])
    # Act
    parsed = parse_provider_value(block)
    # Assert
    assert parsed.omit_request_fields == ["reasoning_effort"]


def test_provider_block_rejects_unknown_field():
    # Arrange
    block = _block(omit_request_fields=["x"])
    # Act
    errors = validate_provider(block)
    # Assert
    assert any("not a request field" in e for e in errors)


def test_native_provider_omission_is_refused_as_unenforceable():
    # Arrange
    block = {
        "hermes_provider": "opencode-go",
        "auth_token_env": "K",
        "omit_request_fields": ["reasoning_effort"],
    }
    # Act
    errors = validate_provider(block)
    # Assert
    assert any("not enforceable" in e for e in errors)


def test_engine_entry_effort_contradicting_omission_is_an_error():
    # Arrange
    entry = {
        "model": "served-model",
        "reasoning_effort": "low",
        "provider": _block(omit_request_fields=["reasoning_effort"]),
    }
    # Act
    errors = validate_engine_entry("served", entry, namespace="spec.engines")
    # Assert
    assert any("contradicts" in e for e in errors)


def test_failover_route_carries_its_omission_into_the_profile():
    # Arrange
    primary = _render(_spec())
    fallback = _render(_spec(omit=["reasoning_effort"]))
    fallback["model"]["default"] = "other-model"
    fallback["model_overrides"] = {
        "custom": {"other-model": {"supports_reasoning": False}}
    }
    # Act
    _merge_model_overrides(primary, fallback, "fallback")
    # Assert
    assert primary["model_overrides"] == {
        "custom": {"other-model": {"supports_reasoning": False}}
    }


def test_failover_routes_disagreeing_on_one_model_are_refused():
    # Arrange
    primary = _render(_spec())
    clash = _render(_spec(omit=["reasoning_effort"]))
    # Act
    # Assert
    with pytest.raises(ValueError, match="different omit_request_fields"):
        _merge_model_overrides(primary, clash, "clash")
