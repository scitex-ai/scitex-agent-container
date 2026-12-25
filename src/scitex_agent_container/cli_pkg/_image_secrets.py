"""Find secrets, private packages and own addresses in the files of an image.

Only rules and paths leave this module, never the text that matched.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ._image_files import Entry

#: Longer than any text the rules look for; kept between two chunks of a file.
_OVERLAP = 4096

SECRET_FILE = re.compile(
    r"(id_(rsa|dsa|ed25519|ecdsa).*|\.env|.*\.(gpg|p12|pfx)|\.credentials\.json"
    r"|\.pgpass|\.netrc|\.pypirc|auth\.json|\.git-credentials|hosts\.yml|token"
    r"|credentials|\.claude\.json)"
)
#: ``rule: (texts of which one must be there, pattern)``. The texts make the
#: search fast: almost every file has none of them.
SECRET_TEXT = {
    name: (needles, re.compile(rb"(?<![A-Za-z0-9])(?:" + pattern + rb")"))
    for name, (needles, pattern) in {
        "anthropic key": ((b"sk-ant-",), rb"sk-ant-[A-Za-z0-9_-]{16}"),
        "openai key": ((b"sk-proj-",), rb"sk-proj-[A-Za-z0-9_-]{20}"),
        "github token": (
            (b"ghp_", b"gho_", b"ghs_", b"ghu_", b"github_pat_"),
            rb"gh[posu]_[A-Za-z0-9]{30}|github_pat_[A-Za-z0-9_]{22}",
        ),
        "gitlab token": ((b"glpat-",), rb"glpat-[A-Za-z0-9_-]{20}"),
        "pypi token": ((b"pypi-AgE",), rb"pypi-AgE[A-Za-z0-9_-]{20}"),
        "npm token": ((b"npm_",), rb"npm_[A-Za-z0-9]{36}"),
        "aws key": ((b"AKIA",), rb"AKIA[0-9A-Z]{16}(?![A-Za-z0-9])"),
        "google key": ((b"AIza",), rb"AIza[0-9A-Za-z_-]{35}"),
        "hugging face token": ((b"hf_",), rb"hf_[A-Za-z0-9]{34}"),
        "slack token": ((b"xox",), rb"xox[abposr]-[0-9A-Za-z-]{20}"),
        "stripe key": ((b"k_live_",), rb"[sr]k_live_[0-9A-Za-z]{16}"),
        "tailscale key": ((b"tskey-",), rb"tskey-[a-z]+-[0-9A-Za-z-]{16}"),
        "telegram bot token": ((b":AA",), rb"[0-9]{8,10}:AA[A-Za-z0-9_-]{33}"),
        "private key": (
            (b"PRIVATE KEY-----",),
            rb"-----BEGIN (?:RSA |OPENSSH |EC |DSA |ENCRYPTED )?PRIVATE KEY-----"
            rb"(?:\s|\\n)+[A-Za-z0-9+/=]{40}",
        ),
    }.items()
}
#: The start of a value; apptainer writes a variable of a Docker image as
#: ``export NAME="${NAME:-"value"}"``.
_VALUE = rb"""=["']?(?:\$\{\w+:-(?!\}))?["']?"""
#: A variable that every program in the image gets, with a value. The 40 hex
#: digits in GPG_KEY of the Python images are the fingerprint of a public key.
_SECRET_VARIABLE = re.compile(
    rb"^\s*export\s+(?!GPG_KEY" + _VALUE + rb"""[0-9A-Fa-f]{40}(?:["'}\s]|\Z))"""
    rb"\w*(?:TOKEN|KEY|SECRET|PASS|DSN)\w*" + _VALUE + rb"""[^\s"'$]""",
    re.M,
)
_ENVIRONMENT = ("/.singularity.d/env/", "/environment", "/etc/environment")


@dataclass(frozen=True)
class Known:
    """Files that look like a secret and are none, and how we know."""

    path: re.Pattern[str]
    rules: tuple[str, ...]
    reason: str


def _known(path: str, rules: tuple[str, ...], reason: str) -> Known:
    return Known(re.compile(path), rules, reason)


_SITE = r"/site-packages/"
#: Each was opened and looked at (2026-12-25). Keep the paths narrow: a new
#: file must be looked at too.
KNOWN: tuple[Known, ...] = (
    _known(
        _SITE + r"(boto3/examples/cloudfront\.rst"
        r"|botocore/data/(iam|sts)/[0-9-]+/examples-1\.json"
        r"|litellm/policy_templates_backup\.json)$",
        ("aws key",),
        "the example keys of Amazon's documentation, which end in EXAMPLE",
    ),
    _known(
        _SITE + r"google/genai/tests/gaos/(__pycache__/)?test_triggers_lifecycle\.",
        ("github token",),
        "a placeholder made of the letter x",
    ),
    _known(
        _SITE + r"litellm/rust_bridge/_rust\.abi3\.so$",
        ("gitlab token", "slack token"),
        "a list of the prefixes that litellm itself looks for",
    ),
    _known(
        _SITE + r"tornado/test/test\.key$",
        ("private key",),
        "key of tornado's own tests",
    ),
    _known(
        r"^/usr/lib/[^/]+/libgnutls\.so\.",
        ("private key",),
        "keys of the self-test of GnuTLS",
    ),
    _known(
        r"^/usr/share/texlive/texmf-dist/scripts/getmap/getmapdl\.lua$",
        ("google key",),
        "key of the author of the TeX package getmap, published by him",
    ),
    _known(
        r"^/usr/share/texlive/texmf-dist/fonts/opentype/public/libertinus-fonts/",
        ("hugging face token",),
        "names of letter pairs in a font",
    ),
    _known(
        r"^/usr/share/(gnupg/distsigkey|texlive/tlpkg/gpg/(pubring|trustdb))\.gpg$",
        ("secret file name",),
        "public keys that GnuPG and TeX Live check downloads with",
    ),
)


class OwnListInvalid(ValueError):
    """The list of own names cannot be used."""


@dataclass(frozen=True)
class OwnNames:
    """What must not leave the company. The list itself is never published."""

    packages: frozenset[str] = frozenset()
    text: re.Pattern[bytes] | None = None

    @classmethod
    def load(cls, path: Path) -> OwnNames:
        """Read ``private_packages`` (names) and ``private_text`` (patterns)."""
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            packages = [str(name) for name in data["private_packages"]]
            patterns = [str(pattern) for pattern in data["private_text"]]
            text = re.compile("|".join(f"(?:{p})" for p in patterns).encode())
        except (OSError, yaml.YAMLError, KeyError, TypeError, re.error) as exc:
            raise OwnListInvalid(f"{path}: {type(exc).__name__}: {exc}") from exc
        if not packages or not patterns:
            raise OwnListInvalid(f"{path}: a list is empty")
        return cls(frozenset(map(_canonical, packages)), text)


@dataclass(frozen=True, order=True)
class Finding:
    rule: str
    path: str
    reason: str = ""


@dataclass
class Report:
    files: int = 0
    size_bytes: int = 0
    findings: list[Finding] = field(default_factory=list)
    known: list[Finding] = field(default_factory=list)


def _canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def rules_of_path(entry: Entry, own: OwnNames) -> Iterable[str]:
    """Rules that the name of a file or folder breaks."""
    name = entry.path.rsplit("/", 1)[-1]
    if entry.chunks is None:
        if name == ".git":
            yield "git history"
        package = re.fullmatch(r"(.+?)-[^-]+\.(dist|egg)-info", name)
        if package and _canonical(package[1]) in own.packages:
            yield "private package"
    elif entry.size and SECRET_FILE.fullmatch(name):
        yield "secret file name"


def rules_of_text(entry: Entry, own: OwnNames) -> set[str]:
    """Rules that the content of a file breaks."""
    found: set[str] = set()
    environment = entry.path.startswith(_ENVIRONMENT)
    tail = b""
    for chunk in entry.chunks or ():
        data = tail + chunk
        for rule, (needles, pattern) in SECRET_TEXT.items():
            if rule not in found and any(needle in data for needle in needles):
                if pattern.search(data):
                    found.add(rule)
        if own.text and "own address" not in found and own.text.search(data):
            found.add("own address")
        if environment and _SECRET_VARIABLE.search(data):
            found.add("secret in the environment")
        tail = data[-_OVERLAP:]
    return found


def _reason(rule: str, path: str, internal: bool) -> str:
    """Why this is no secret, or ``""``."""
    in_a_package = re.search(r"/(site|dist)-packages/", path)
    if internal and rule == "own address" and in_a_package:
        return "in an installed package; private ones have a rule of their own"
    for known in KNOWN:
        if rule in known.rules and known.path.search(path):
            return known.reason
    return ""


def inspect(entries: Iterable[Entry], own: OwnNames, internal: bool = False) -> Report:
    """Apply every rule to every entry.

    *internal*: the image stays with us, so own addresses inside installed
    packages are known. In an image for others they are findings.
    """
    report = Report()
    for entry in entries:
        if entry.chunks is not None:
            report.files += 1
            report.size_bytes += entry.size
        for rule in {*rules_of_path(entry, own), *rules_of_text(entry, own)}:
            reason = _reason(rule, entry.path, internal)
            finding = Finding(rule, entry.path, reason)
            (report.known if reason else report.findings).append(finding)
    report.findings.sort()
    report.known.sort()
    return report


__all__ = [
    "Finding",
    "KNOWN",
    "OwnListInvalid",
    "OwnNames",
    "Report",
    "SECRET_TEXT",
    "inspect",
    "rules_of_path",
    "rules_of_text",
]
