"""``spec.sandbox`` parsing: explicit keys, refusals that keep the seal tight."""

from __future__ import annotations

import pytest

from scitex_agent_container._sandbox._spec import (
    parse_allow_entry,
    parse_forward_entry,
    parse_sandbox,
    parse_size_mb,
)


def _block(**over):
    block = {
        "egress": {"allow": ["opencode.ai:443", "pypi.org:443"]},
        "env": {"allow": ["SCITEX_STORE_DSN"], "model_key": "MODEL_KEY"},
        "run": {"root": "/scratch/someone/sac-runs", "size": "4G", "after": "remove"},
    }
    block.update(over)
    return {"sandbox": block}


def test_absent_block_is_not_sandboxed():
    # Arrange
    # Act
    sb = parse_sandbox({})
    # Assert
    assert sb is None


def test_full_block_parses_allowlist():
    # Arrange
    # Act
    sb = parse_sandbox(_block())
    # Assert
    assert sb.egress_allow == (("opencode.ai", 443), ("pypi.org", 443))


def test_size_is_megabytes():
    # Arrange
    # Act
    sb = parse_sandbox(_block())
    # Assert
    assert sb.run_size_mb == 4096


def test_unknown_key_is_refused():
    # Arrange
    spec = _block(network={"open": True})
    # Act
    # Assert
    with pytest.raises(ValueError, match="unknown keys"):
        parse_sandbox(spec)


def test_missing_key_is_refused():
    # Arrange
    spec = _block(env={"allow": []})
    # Act
    # Assert
    with pytest.raises(ValueError, match="missing required keys"):
        parse_sandbox(spec)


def test_empty_allowlist_is_refused():
    # Arrange
    spec = _block(egress={"allow": []})
    # Act
    # Assert
    with pytest.raises(ValueError, match="NON-EMPTY"):
        parse_sandbox(spec)


@pytest.mark.parametrize("root", ["/tmp/runs", "/var/tmp/x", "/dev/shm/x"])
def test_tmp_run_root_is_refused(root):
    # Arrange
    spec = _block(run={"root": root, "size": "1G", "after": "remove"})
    # Act
    # Assert
    with pytest.raises(ValueError, match="never tmp"):
        parse_sandbox(spec)


def _memory_run(root, in_memory=True):
    run = {"root": root, "size": "1G", "after": "remove", "in_memory": in_memory}
    return _block(run=run)


def test_a_run_root_in_memory_is_accepted_when_it_is_stated():
    # Arrange
    spec = _memory_run("/dev/shm/x")
    # Act
    sb = parse_sandbox(spec)
    # Assert
    assert sb.run_root == "/dev/shm/x"


@pytest.mark.parametrize("root", ["/scratch/x", "/tmp/x", "/dev/shm", "/dev/shm/../x"])
def test_an_in_memory_run_root_on_a_disk_is_refused(root):
    # Arrange
    spec = _memory_run(root)
    # Act
    # Assert
    with pytest.raises(ValueError, match="below /dev/shm"):
        parse_sandbox(spec)


def test_in_memory_must_be_true_or_false():
    # Arrange
    spec = _memory_run("/dev/shm/x", in_memory="yes")
    # Act
    # Assert
    with pytest.raises(ValueError, match="true or false"):
        parse_sandbox(spec)


def test_unknown_after_mode_is_refused():
    # Arrange
    spec = _block(run={"root": "/scratch/x", "size": "1G", "after": "keep"})
    # Act
    # Assert
    with pytest.raises(ValueError, match="after"):
        parse_sandbox(spec)


@pytest.mark.parametrize(
    "entry",
    [
        "https://pypi.org:443",
        "pypi.org",
        "*.github.com:443",
        "10.0.0.1:443",
        "pypi.org:0",
    ],
)
def test_bad_allow_entries_are_refused(entry):
    # Arrange
    # Act
    # Assert
    with pytest.raises(ValueError):
        parse_allow_entry(entry)


def test_allow_entry_is_lowercased():
    # Arrange
    # Act
    got = parse_allow_entry("PyPI.org:443")
    # Assert
    assert got == ("pypi.org", 443)


@pytest.mark.parametrize("size", ["4K", "", "G", "-1G"])
def test_bad_sizes_are_refused(size):
    # Arrange
    # Act
    # Assert
    with pytest.raises(ValueError):
        parse_size_mb(size)


# ---------------------------------------------------- egress.forward --
# ------------------------------------------------------------- the spec --
def _forward_block(forward, allow=None):
    return {
        "sandbox": {
            "egress": {"allow": allow or [], "forward": forward},
            "env": {"allow": [], "model_key": "MODEL_KEY"},
            "run": {"root": "/scratch/someone/runs", "size": "1G", "after": "remove"},
        }
    }


def test_spec_forward_parses_listen_and_target():
    # Arrange
    spec = _forward_block([{"listen": "127.0.0.1:3129", "to": "127.0.0.1:18780"}])
    # Act
    sb = parse_sandbox(spec)
    # Assert
    assert sb.egress_forward == ((3129, "127.0.0.1", 18780),)


def test_spec_forward_renders_netgw_argument():
    # Arrange
    spec = _forward_block([{"listen": "127.0.0.1:3129", "to": "[::1]:8000"}])
    # Act
    got = parse_sandbox(spec).egress_forward_strings
    # Assert
    assert got == ["3129=[::1]:8000"]


def test_forward_alone_satisfies_the_allowlist_requirement():
    # Arrange
    spec = _forward_block([{"listen": "127.0.0.1:3129", "to": "127.0.0.1:18780"}])
    # Act
    sb = parse_sandbox(spec)
    # Assert
    assert sb.egress_allow == ()


def test_spec_without_forward_still_parses():
    # Arrange
    spec = _forward_block(None, allow=["pypi.org:443"])
    del spec["sandbox"]["egress"]["forward"]
    # Act
    sb = parse_sandbox(spec)
    # Assert
    assert sb.egress_forward == ()


def test_ipv4_mapped_target_is_canonicalised():
    # Arrange
    entry = {"listen": "127.0.0.1:3129", "to": "[::ffff:127.0.0.1]:18780"}
    # Act
    got = parse_forward_entry(entry)
    # Assert
    assert got == (3129, "127.0.0.1", 18780)


@pytest.mark.parametrize(
    "entry,match",
    [
        ({"listen": "127.0.0.1:3129", "to": "localhost:18780"}, "IP literal"),
        ({"listen": "127.0.0.1:3129", "to": "model.example.org:80"}, "IP literal"),
        ({"listen": "0.0.0.0:3129", "to": "127.0.0.1:18780"}, "listen must be"),
        ({"listen": "127.0.0.1:3128", "to": "127.0.0.1:18780"}, "gateway's own"),
        ({"listen": "127.0.0.1:3129", "to": "0.0.0.0:18780"}, "single host"),
        ({"listen": "127.0.0.1:3129", "to": "224.0.0.1:18780"}, "single host"),
        ({"listen": "127.0.0.1:3129", "to": "127.0.0.1:0"}, "port"),
        ({"listen": "127.0.0.1:3129", "to": "127.0.0.1"}, "IP:PORT"),
        ({"listen": "127.0.0.1:3129"}, "missing required keys"),
        ({"listen": "127.0.0.1:3129", "to": "127.0.0.1:1", "via": "x"}, "unknown"),
        ("127.0.0.1:3129=127.0.0.1:18780", "mapping"),
    ],
)
def test_bad_forward_entries_are_refused(entry, match):
    # Arrange
    # Act
    # Assert
    with pytest.raises(ValueError, match=match):
        parse_forward_entry(entry)


def test_duplicate_listen_port_is_refused():
    # Arrange
    spec = _forward_block(
        [
            {"listen": "127.0.0.1:3129", "to": "127.0.0.1:18780"},
            {"listen": "127.0.0.1:3129", "to": "127.0.0.1:18781"},
        ]
    )
    # Act
    # Assert
    with pytest.raises(ValueError, match="used twice"):
        parse_sandbox(spec)


# ------------------------------------------------ host-side preflights --
def _cfg(forward):
    from scitex_agent_container.config import AgentConfig

    return AgentConfig(
        name="sealed-f",
        runtime="tui",
        workdir="/w",
        sandbox=parse_sandbox(_forward_block(forward)),
    )


@pytest.mark.parametrize(
    "url,expected",
    [
        ("http://127.0.0.1:3129/v1", "http://127.0.0.1:18780/v1"),
        (
            "http://127.0.0.1:3129/v1/chat/completions",
            "http://127.0.0.1:18780/v1/chat/completions",
        ),
        ("http://127.0.0.1:3130/v1", "http://127.0.0.1:3130/v1"),
        ("https://opencode.ai/zen/go/v1", "https://opencode.ai/zen/go/v1"),
    ],
)
def test_host_probe_uses_the_forward_target(url, expected):
    # Arrange: the key-liveness preflight runs on the HOST, where 3129 is not
    from scitex_agent_container._sandbox._spec import host_view_url

    cfg = _cfg([{"listen": "127.0.0.1:3129", "to": "127.0.0.1:18780"}])
    # Act
    got = host_view_url(cfg, url)
    # Assert
    assert got == expected


def test_host_probe_url_is_unchanged_without_a_sandbox():
    # Arrange
    from scitex_agent_container._sandbox._spec import host_view_url
    from scitex_agent_container.config import AgentConfig

    cfg = AgentConfig(name="plain", runtime="tui", workdir="/w")
    # Act
    got = host_view_url(cfg, "http://127.0.0.1:3129/v1")
    # Assert
    assert got == "http://127.0.0.1:3129/v1"
