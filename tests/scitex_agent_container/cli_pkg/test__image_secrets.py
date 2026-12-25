"""What counts as a secret in an image, and what is known to be none.

The examples are put together at run time: no file of this repository holds
text that looks like a key.
"""

from __future__ import annotations

import pytest

from scitex_agent_container.cli_pkg import _image_secrets as secrets
from scitex_agent_container.cli_pkg._image_files import Entry, read_image

ABC = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJ"
EXAMPLES = {
    "anthropic key": "sk-" + "ant-" + ABC,
    "openai key": "sk-" + "proj-" + ABC,
    "github token": "gh" + "p_" + ABC,
    "gitlab token": "gl" + "pat-" + ABC,
    "pypi token": "pypi-" + "AgE" + ABC,
    "npm token": "np" + "m_" + ABC,
    "aws key": "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "google key": "AI" + "za" + ABC,
    "hugging face token": "h" + "f_" + ABC,
    "slack token": "xo" + "xb-" + ABC,
    "stripe key": "sk" + "_live_" + ABC,
    "tailscale key": "ts" + "key-auth-" + ABC,
    "telegram bot token": "123456789" + ":AA" + ABC,
    "private key": "-----BEGIN OPENSSH " + "PRIVATE KEY-----\n" + ABC,
}
OWN = secrets.OwnNames(frozenset({"our-secret-tool"}), None)


def _file(path: str, *chunks: bytes) -> Entry:
    return Entry(path, sum(map(len, chunks)), iter(chunks))


def test_every_rule_has_an_example():
    # Arrange
    rules = set(secrets.SECRET_TEXT)
    # Act
    covered = set(EXAMPLES)
    # Assert
    assert covered == rules


@pytest.mark.parametrize("rule", sorted(EXAMPLES))
def test_a_secret_is_found(rule):
    # Arrange
    entry = _file("/root/notes", b"x = '" + EXAMPLES[rule].encode() + b"'")
    # Act
    report = secrets.inspect([entry], OWN)
    # Assert
    assert report.findings == [secrets.Finding(rule, "/root/notes")]


def test_a_secret_between_two_chunks_is_found():
    # Arrange
    text = b"." * 5000 + EXAMPLES["pypi token"].encode()
    entry = _file("/data", text[:5010], text[5010:])
    # Act
    report = secrets.inspect([entry], OWN)
    # Assert
    assert [finding.rule for finding in report.findings] == ["pypi token"]


@pytest.mark.parametrize(
    "text", ["task-ant-" + ABC, "sk-" + "ant-...", "-----BEGIN PUBLIC KEY-----\n" + ABC]
)
def test_similar_text_is_not_a_secret(text):
    # Arrange
    entry = _file("/doc", text.encode())
    # Act
    report = secrets.inspect([entry], OWN)
    # Assert
    assert report.findings == []


@pytest.mark.parametrize(
    ("path", "content", "rules"),
    [
        ("/root/.netrc", b"x", ["secret file name"]),
        ("/root/.ssh/id_ed25519", b"x", ["secret file name"]),
        ("/root/.env", b"", []),
        ("/root/env.md", b"x", []),
    ],
)
def test_files_that_usually_hold_secrets_are_found_by_name(path, content, rules):
    # Arrange
    entry = _file(path, content)
    # Act
    report = secrets.inspect([entry], OWN)
    # Assert
    assert [finding.rule for finding in report.findings] == rules


@pytest.mark.parametrize(
    ("line", "rules"),
    [
        ('export API_KEY="abc"', ["secret in the environment"]),
        ('export API_KEY=""', []),
        ("export PATH=/usr/bin", []),
        # What apptainer writes for a variable of a Docker image.
        ('export API_KEY="${API_KEY:-"abc"}"', ["secret in the environment"]),
        ('export API_KEY="${API_KEY:-abc}"', ["secret in the environment"]),
        ('export API_KEY="${API_KEY:-""}"', []),
        ('export API_KEY="${API_KEY:-}"', []),
        ('export API_KEY="$OTHER"', []),
        ('export API_KEY="${API_KEY:-"$OTHER"}"', []),
        # The Python images name the public key of a release by its fingerprint.
        ('export GPG_KEY="${GPG_KEY:-"' + "0A" * 20 + '"}"', []),
        ("export GPG_KEY=" + "0A" * 20, []),
        ('export GPG_KEY="${GPG_KEY:-"abc"}"', ["secret in the environment"]),
        ("export GPG_KEY=" + "0A" * 21, ["secret in the environment"]),
        ("export API_KEY=" + "0A" * 20, ["secret in the environment"]),
    ],
)
def test_secrets_in_the_environment_are_found(line, rules):
    # Arrange
    entry = _file("/.singularity.d/env/10-docker2singularity.sh", line.encode())
    # Act
    report = secrets.inspect([entry], OWN)
    # Assert
    assert [finding.rule for finding in report.findings] == rules


def test_a_secret_in_the_environment_of_a_sandbox_is_found(tmp_path):
    # Arrange
    script = tmp_path / ".singularity.d/env/90-environment.sh"
    script.parent.mkdir(parents=True)
    script.write_text("export API_KEY=abc\n")
    # Act
    report = secrets.inspect(read_image(tmp_path), OWN)
    # Assert
    assert [finding.rule for finding in report.findings] == [
        "secret in the environment"
    ]


@pytest.mark.parametrize(
    ("folder", "rules"),
    [
        ("/opt/x/.git", ["git history"]),
        ("/lib/our_secret_tool-1.0.dist-info", ["private package"]),
        ("/lib/numpy-2.0.dist-info", []),
    ],
)
def test_folders_that_must_not_be_there_are_found(folder, rules):
    # Arrange
    entry = Entry(folder)
    # Act
    report = secrets.inspect([entry], OWN)
    # Assert
    assert [finding.rule for finding in report.findings] == rules


@pytest.fixture
def own_list(tmp_path):
    path = tmp_path / "own.yaml"
    path.write_text(
        "private_packages: [Our_Secret]\nprivate_text: ['corp\\.example']\n"
    )
    return path


@pytest.mark.parametrize(
    ("path", "internal", "found", "known"),
    [
        ("/etc/hosts", False, 1, 0),
        ("/etc/hosts", True, 1, 0),
        ("/usr/local/lib/python3.12/site-packages/public/x.py", False, 1, 0),
        ("/usr/local/lib/python3.12/site-packages/public/x.py", True, 0, 1),
    ],
)
def test_own_addresses_in_packages_are_known_only_in_an_internal_image(
    own_list, path, internal, found, known
):
    # Arrange
    own = secrets.OwnNames.load(own_list)
    # Act
    report = secrets.inspect([_file(path, b"db.corp.example")], own, internal)
    # Assert
    assert (len(report.findings), len(report.known)) == (found, known)


def test_names_of_private_packages_are_compared_as_pypi_does(own_list):
    # Arrange
    path = own_list
    # Act
    own = secrets.OwnNames.load(path)
    # Assert
    assert own.packages == {"our-secret"}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "private_packages: [a]\n",
        "private_packages: []\nprivate_text: []\n",
        "private_packages: [a]\nprivate_text: ['(']\n",
    ],
)
def test_an_unusable_own_list_is_an_error(tmp_path, text):
    # Arrange
    path = tmp_path / "own.yaml"
    path.write_text(text)
    # Act
    call = pytest.raises(secrets.OwnListInvalid)
    # Assert
    with call:
        secrets.OwnNames.load(path)


def test_every_known_example_has_a_reason():
    # Arrange
    known = secrets.KNOWN
    # Act
    silent = [entry for entry in known if not entry.reason or not entry.rules]
    # Assert
    assert silent == []


@pytest.mark.parametrize(
    ("folder", "found", "known"),
    [
        ("/usr/lib/python3/site-packages/tornado/test", 0, 1),
        ("/root/tornado/test", 1, 0),
    ],
)
def test_a_known_example_counts_apart_only_in_its_place(folder, found, known):
    # Arrange
    entry = _file(f"{folder}/test.key", EXAMPLES["private key"].encode())
    # Act
    report = secrets.inspect([entry], OWN)
    # Assert
    assert (len(report.findings), len(report.known)) == (found, known)
