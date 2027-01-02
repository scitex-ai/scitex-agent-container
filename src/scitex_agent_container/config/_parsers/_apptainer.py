"""Parser for ``spec.apptainer`` (F-CS18).

v3-realign promoted several knobs from top-level ``spec``: ``image``,
``binds``, ``env``, ``raw_args``, ``container_workdir``. All five MUST
be wired here — missing any one of them re-introduces silent default
fallback at runtime.
"""

from __future__ import annotations


def parse_apptainer(spec: dict):
    """Parse spec.apptainer (F-CS18).

    Three optional fields wire the apptainer-specific build extension:

      * ``post`` — shell snippet for apptainer's ``%post`` block.
      * ``environment`` — KEY=VAL dict for ``%environment``.
      * ``def_file`` — path to a hand-authored ``.def`` (overrides the
        synthesised one).

    Empty / missing block → default ApptainerSpec (no extension).
    """
    from .._launch_limits import launch_guard_of, memory_max_of
    from .._types import ApptainerSpec

    raw = spec.get("apptainer", {}) or {}
    if not isinstance(raw, dict):
        return ApptainerSpec()
    env_raw = raw.get("environment", {}) or {}
    if not isinstance(env_raw, dict):
        env_raw = {}
    # v3-realign: apptainer.env (engine-scoped env vars, promoted from
    # top-level spec.env per §3).
    apt_env_raw = raw.get("env", {}) or {}
    if not isinstance(apt_env_raw, dict):
        apt_env_raw = {}
    # v3-realign: apptainer.binds — accepts the new shorthand
    # ``host:container[:mode]`` strings OR legacy ``{src, dst, mode}`` dicts
    # (normalised to strings). The SOURCE side (everything before the
    # first colon) is expanded against the operator's environment:
    # ``~`` -> ``$HOME``, ``$VAR`` / ``${VAR}`` -> env value. Apptainer
    # itself does NOT expand env vars in --bind, so we have to do it
    # in sac so spec.yaml stays operator-agnostic (``~/proj/foo`` works
    # for every operator without hardcoding their username).
    import os

    def _expand_bind_src(bind_str: str) -> str:
        # Split off the first colon — that's the source/target boundary.
        # The target side (and optional :mode) stays verbatim; only the
        # source needs expansion.
        if ":" not in bind_str:
            return os.path.expanduser(os.path.expandvars(bind_str))
        src, _, rest = bind_str.partition(":")
        return f"{os.path.expanduser(os.path.expandvars(src))}:{rest}"

    def _validate_dst(bind_str: str) -> None:
        # Apptainer rejects relative paths on the destination side with
        # the opaque "destination must be an absolute path" error.
        # Fail fast at parse time with a clear message. The destination
        # is everything between the first and second colon.
        if ":" not in bind_str:
            return
        _, _, rest = bind_str.partition(":")
        dst = rest.split(":", 1)[0]
        if not dst:
            return
        if dst.startswith("~") or dst.startswith("$"):
            raise ValueError(
                f"apptainer.binds[{bind_str!r}]: destination side "
                f"{dst!r} must be an absolute path (apptainer does not "
                "expand ~ or $VAR on bind targets). Use /home/agent/... "
                "(D5 canonical HOME) or another absolute path."
            )
        if not dst.startswith("/"):
            raise ValueError(
                f"apptainer.binds[{bind_str!r}]: destination side "
                f"{dst!r} must be absolute."
            )

    binds_raw = raw.get("binds", []) or []
    binds: list[str] = []
    if isinstance(binds_raw, list):
        for item in binds_raw:
            if isinstance(item, str) and item:
                _validate_dst(item)
                binds.append(_expand_bind_src(item))
            elif isinstance(item, dict):
                src = str(item.get("src", "") or "")
                dst = str(item.get("dst", "") or "")
                mode = str(item.get("mode", "") or "")
                if src and dst:
                    if (
                        dst.startswith("~")
                        or dst.startswith("$")
                        or not dst.startswith("/")
                    ):
                        raise ValueError(
                            f"apptainer.binds dict {item!r}: dst {dst!r} "
                            "must be an absolute path (apptainer rejects "
                            "~/$VAR/relative bind targets)."
                        )
                    src = os.path.expanduser(os.path.expandvars(src))
                    binds.append(f"{src}:{dst}:{mode}" if mode else f"{src}:{dst}")
    raw_args_raw = raw.get("raw_args", []) or []
    raw_args = [str(a) for a in raw_args_raw] if isinstance(raw_args_raw, list) else []
    return ApptainerSpec(
        image=str(raw.get("image", "") or ""),
        binds=binds,
        env={str(k): str(v) for k, v in apt_env_raw.items()},
        raw_args=raw_args,
        container_workdir=str(raw.get("container_workdir", "/work") or "/work"),
        post=str(raw.get("post", "") or ""),
        environment={str(k): str(v) for k, v in env_raw.items()},
        def_file=str(raw.get("def_file", "") or ""),
        nv=bool(raw.get("nv", False)),
        rocm=bool(raw.get("rocm", False)),
        # ``--fakeroot`` (uid 0 inside via userns). Previously dropped by
        # the parser → the YAML key silently no-op'd. Parse it so the
        # curated iso-prepend can emit ``--fakeroot`` (always in a valid
        # position — see _apptainer_iso_flags + _apptainer_argv_guard).
        fakeroot=bool(raw.get("fakeroot", False)),
        overlay=str(raw.get("overlay", "") or ""),
        overlay_size=str(raw.get("overlay_size", "") or ""),
        overlay_create_if_missing=bool(raw.get("overlay_create_if_missing", True)),
        # /tmp scratch sizing. Absent key → dataclass default "2G".
        # Explicit "" (or null) → opt-out (legacy 64 MB session tmpfs).
        # `raw.get(k, default) or default` would collapse "" to the
        # default, so distinguish "absent" from "present-but-empty".
        tmpfs_size=(str(raw["tmpfs_size"]) if raw.get("tmpfs_size") is not None else "")
        if "tmpfs_size" in raw
        else "2G",
        memory_max=memory_max_of(raw),
        launch_guard=launch_guard_of(raw),
        relaxed=bool(raw.get("relaxed", False)),
        # JAILED-capsule mount-boundary opt-in (security guardrail — see
        # runtimes/_apptainer_jail.py). Solver-group specs are jailed
        # automatically regardless of this flag; other capsule types set
        # ``jail: true`` to opt in.
        jail=bool(raw.get("jail", False)),
        nested_build=bool(raw.get("nested_build", False)),
    )
