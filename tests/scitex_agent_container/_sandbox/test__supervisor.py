"""Supervisor pieces that seal a launch: env flags, path rewrite, process env."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from scitex_agent_container._sandbox._supervisor import (
    EXIT_SETUP,
    SizeWatchdog,
    main,
    minimal_process_env,
    rewrite_run_paths,
    run_dir_bytes,
    seal_env_flags,
)

ALLOWED = frozenset({"KEEP", "MODEL_KEY"})


def test_disallowed_env_flag_is_dropped(tmp_path):
    # Arrange
    argv = ["apptainer", "exec", "--env", "KEEP=1", "--env", "FLEET_ID=x", "img"]
    # Act
    out, _ = seal_env_flags(argv, ALLOWED, tmp_path)
    # Assert
    assert out == ["apptainer", "exec", "--env", "KEEP=1", "img"]


def test_glued_env_flag_is_sealed_too(tmp_path):
    # Arrange
    argv = ["--env=FLEET_ID=x", "--env=KEEP=1"]
    # Act
    out, _ = seal_env_flags(argv, ALLOWED, tmp_path)
    # Assert
    assert out == ["--env", "KEEP=1"]


def test_env_file_is_rewritten_with_allowed_lines_only(tmp_path):
    # Arrange
    src = tmp_path / "in.env"
    src.write_text("MODEL_KEY=v\nGITHUB_TOKEN=g\nexport KEEP=2\n")
    secrets = tmp_path / "secrets"
    out, _ = seal_env_flags(["--env-file", str(src)], ALLOWED, secrets)
    # Act
    text = Path(out[1]).read_text()
    # Assert
    assert text == "MODEL_KEY=v\nKEEP=2\n"


def test_sealed_env_file_is_owner_only(tmp_path):
    # Arrange
    src = tmp_path / "in.env"
    src.write_text("MODEL_KEY=v\n")
    out, _ = seal_env_flags(["--env-file", str(src)], ALLOWED, tmp_path / "s")
    # Act
    mode = os.stat(out[1]).st_mode & 0o777
    # Assert
    assert mode == 0o600


def test_dropped_names_are_reported_without_values(tmp_path):
    # Arrange
    src = tmp_path / "in.env"
    src.write_text("GITHUB_TOKEN=secretvalue\n")
    # Act
    _, names = seal_env_flags(
        ["--env", "X=1", "--env-file", str(src)], ALLOWED, tmp_path
    )
    # Assert
    assert names == {"passed": [], "dropped": ["GITHUB_TOKEN", "X"]}


def test_users_own_e_flag_reaches_the_program(tmp_path):
    # Arrange
    argv = ["apptainer", "exec", "--env", "FLEET_ID=x", "img", "test", "-e", "a.txt"]
    # Act
    out, _ = seal_env_flags(argv, ALLOWED, tmp_path, image="img")
    # Assert
    assert out == ["apptainer", "exec", "img", "test", "-e", "a.txt"]


def test_users_own_env_file_is_passed_on(tmp_path):
    # Arrange
    src = tmp_path / "home" / "app.env"
    src.parent.mkdir()
    src.write_text("GITHUB_TOKEN=x\n")
    argv = ["apptainer", "exec", "img", "tool", "--env-file", str(src)]
    # Act
    out, _ = seal_env_flags(
        argv, ALLOWED, tmp_path / "s", scrub_roots=(src.parent,), image="img"
    )
    # Assert
    assert out == argv


def test_users_own_env_file_is_left_on_the_host(tmp_path):
    # Arrange
    src = tmp_path / "home" / "app.env"
    src.parent.mkdir()
    src.write_text("GITHUB_TOKEN=x\n")
    argv = ["apptainer", "exec", "img", "tool", "--env-file", str(src)]
    # Act
    seal_env_flags(
        argv, ALLOWED, tmp_path / "s", scrub_roots=(src.parent,), image="img"
    )
    # Assert
    assert src.read_text() == "GITHUB_TOKEN=x\n"


def test_image_path_as_a_bind_value_does_not_end_the_seal(tmp_path):
    # Arrange
    argv = ["apptainer", "exec", "--bind", "img", "--env", "FLEET_ID=x", "img", "ls"]
    # Act
    out, _ = seal_env_flags(argv, ALLOWED, tmp_path, image="img")
    # Assert
    assert out == ["apptainer", "exec", "--bind", "img", "img", "ls"]


def test_everything_is_sealed_when_the_image_is_not_found(tmp_path):
    # Arrange
    argv = ["apptainer", "exec", "other", "tool", "--env", "FLEET_ID=x"]
    # Act
    out, _ = seal_env_flags(argv, ALLOWED, tmp_path, image="img")
    # Assert
    assert out == ["apptainer", "exec", "other", "tool"]


def test_run_link_paths_are_rewritten_at_boundaries():
    # Arrange
    argv = [
        "--bind",
        "/s/sandbox/run/home:/home/agent",
        "/s/sandbox/runner",
        "--overlay",
        "/s/sandbox/run/ov.img",
    ]
    # Act
    out = rewrite_run_paths(argv, {"/s/sandbox/run": "/scratch/r1"})
    # Assert
    assert out == [
        "--bind",
        "/scratch/r1/home:/home/agent",
        "/s/sandbox/runner",
        "--overlay",
        "/scratch/r1/ov.img",
    ]


def test_process_env_carries_no_host_variable():
    # Arrange
    parent = {
        "TERM": "xterm",
        "SCITEX_STORE_DSN": "x",
        "GITHUB_TOKEN": "y",
        "APPTAINER_BIND": "/a",
    }
    # Act
    env = minimal_process_env(parent)
    # Assert
    assert set(env) == {"PATH", "HOME", "USER", "LOGNAME", "LANG", "TERM"}


def test_unprepared_run_refuses_to_launch(tmp_path):
    # Arrange
    argv = [
        "--state-dir",
        str(tmp_path),
        "--agent",
        "a",
        "--image",
        "x.sif",
        "--",
        "true",
    ]
    # Act
    rc = main(argv)
    # Assert
    assert rc == EXIT_SETUP


def test_run_dir_bytes_ignores_out_and_secrets(tmp_path):
    # Arrange
    for d in ("home", "out", "secrets"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "f").write_bytes(b"x" * 100_000)
    # Act
    used = run_dir_bytes(tmp_path)
    # Assert
    assert 100_000 <= used < 200_000


def test_size_watchdog_terminates_an_oversized_run(tmp_path):
    # Arrange
    (tmp_path / "home").mkdir()
    (tmp_path / "home" / "big").write_bytes(b"x" * 2_000_000)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    dog = SizeWatchdog(tmp_path, 1_000_000, child, poll_s=0.1)
    # Act
    dog.start()
    rc = child.wait(timeout=10)
    # Assert
    assert rc != 0 and dog.exceeded_at_bytes >= 2_000_000


def _prepared_run(tmp_path):
    import json

    state = tmp_path / "state"
    run = tmp_path / "run"
    for d in ("home", "out", "secrets", "rt/sock"):
        (run / d).mkdir(parents=True)
    (run / "out" / "outcome.json").write_text(json.dumps({"status": "prepared"}))
    (state / "sandbox").mkdir(parents=True)
    (state / "sandbox" / "run").symlink_to(run)
    image = tmp_path / "x.sif"
    image.write_bytes(b"img")
    return state, run, image


def _supervise(state, image, cmd):
    return subprocess.Popen(
        [sys.executable, "-m", "scitex_agent_container._sandbox", "supervise",
         "--state-dir", str(state), "--agent", "a", "--image", str(image), "--", *cmd],
    )  # fmt: skip


def test_natural_exit_code_is_recorded(tmp_path):
    # Arrange
    state, run, image = _prepared_run(tmp_path)
    proc = _supervise(state, image, [sys.executable, "-c", "raise SystemExit(7)"])
    # Act
    proc.wait(timeout=60)
    # Assert
    assert (run / "out" / "exit_code").read_text() == "7\n"


def test_sigterm_is_recorded_before_the_container_exits(tmp_path):
    # Arrange
    import json
    import signal
    import time

    state, run, image = _prepared_run(tmp_path)
    proc = _supervise(
        state, image, [sys.executable, "-c", "import time; time.sleep(60)"]
    )
    deadline = time.monotonic() + 30
    while json.loads((run / "out" / "outcome.json").read_text())["status"] != "running":
        if time.monotonic() > deadline:
            raise TimeoutError("supervisor never reached 'running'")
        time.sleep(0.1)
    # Act
    proc.send_signal(signal.SIGTERM)
    proc.wait(timeout=30)
    rec = json.loads((run / "out" / "outcome.json").read_text())
    # Assert
    assert rec["exit"]["signal"] == signal.SIGTERM and rec["status"] == "exited"


def test_stop_during_container_launch_still_reaches_the_container(tmp_path):
    # Arrange
    # A stop can be handled while Popen is still starting the container
    # (the signal mask is per-thread; helper threads can take it). Signal
    # the supervisor the instant its record says "running", many times: the
    # container must be stopped every time, never left running.
    import json
    import signal
    import time

    hung = 0
    for attempt in range(15):
        base = tmp_path / f"r{attempt}"
        base.mkdir()
        state, run, image = _prepared_run(base)
        proc = _supervise(
            state, image, [sys.executable, "-c", "import time; time.sleep(60)"]
        )
        outcome = run / "out" / "outcome.json"
        deadline = time.monotonic() + 30
        while json.loads(outcome.read_text())["status"] == "prepared":
            if time.monotonic() > deadline:
                break
            time.sleep(0.001)
        # Act
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            hung += 1
            proc.kill()
            proc.wait(timeout=20)
    # Assert
    assert hung == 0


def test_env_file_in_a_readable_dir_is_scrubbed_in_place(tmp_path):
    # Arrange
    home = tmp_path / "home"
    home.mkdir()
    src = home / ".env"
    src.write_text("MODEL_KEY=v\nGITHUB_TOKEN=g\n")
    # Act
    seal_env_flags(
        ["--env-file", str(src)], ALLOWED, tmp_path / "s", scrub_roots=(home,)
    )
    # Assert
    assert src.read_text() == "MODEL_KEY=v\n"


def test_env_file_with_nothing_allowed_is_removed(tmp_path):
    # Arrange
    state = tmp_path / "state"
    (state / "secret-env").mkdir(parents=True)
    src = state / "secret-env" / "apptainer.env"
    src.write_text("SAC_LISTEN_BEARER=b\n")
    # Act
    seal_env_flags(
        ["--env-file", str(src)], ALLOWED, tmp_path / "s", scrub_roots=(state,)
    )
    # Assert
    assert not src.exists()


def test_env_file_outside_readable_dirs_is_left_alone(tmp_path):
    # Arrange
    src = tmp_path / "elsewhere.env"
    src.write_text("GITHUB_TOKEN=g\n")
    # Act
    seal_env_flags(
        ["--env-file", str(src)],
        ALLOWED,
        tmp_path / "s",
        scrub_roots=(tmp_path / "home",),
    )
    # Assert
    assert src.read_text() == "GITHUB_TOKEN=g\n"


def test_exit_after_a_sac_stop_request_is_attributed_to_sac(tmp_path):
    # Arrange
    import json

    state, run, image = _prepared_run(tmp_path)
    (run / "out" / "stop_requested.json").write_text(
        json.dumps({"t": "x", "by": "sac agents stop"})
    )
    proc = _supervise(state, image, [sys.executable, "-c", "raise SystemExit(1)"])
    # Act
    proc.wait(timeout=60)
    rec = json.loads((run / "out" / "outcome.json").read_text())
    # Assert
    assert (rec["exit"]["code"], rec["exit"]["stopped_by"]) == (1, "sac")


def test_exit_without_a_stop_request_is_not_attributed(tmp_path):
    # Arrange
    import json

    state, run, image = _prepared_run(tmp_path)
    proc = _supervise(state, image, [sys.executable, "-c", "raise SystemExit(3)"])
    # Act
    proc.wait(timeout=60)
    rec = json.loads((run / "out" / "outcome.json").read_text())
    # Assert
    assert rec["exit"] == {"code": 3}


# ---------------------------------------------------------------------------
# supervise() options used by the plain-command run (sac sandbox exec):
# deadline, stdout/stderr tee and caller-stop attribution.
# ---------------------------------------------------------------------------
_SUPERVISE_PY = """
import json, sys
from pathlib import Path
from scitex_agent_container._sandbox._supervisor import SuperviseOptions, supervise
a = json.loads(sys.argv[1])
opts = SuperviseOptions(image=a["image"], timeout_s=a["timeout"], tee=True, stop_by="caller")
sys.exit(supervise(Path(a["run"]), a["cmd"], opts))
"""
SLEEP_60 = [sys.executable, "-c", "import time; time.sleep(60)"]


def _supervise_direct(run, image, cmd, timeout=0.0):
    import json

    arg = json.dumps(
        {"run": str(run), "image": str(image), "cmd": cmd, "timeout": timeout}
    )
    return subprocess.Popen(
        [sys.executable, "-c", _SUPERVISE_PY, arg],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _outcome(run):
    import json

    return json.loads((run / "out" / "outcome.json").read_text())


def test_deadline_ends_the_run_with_the_timeout_status(tmp_path):
    # Arrange
    _, run, image = _prepared_run(tmp_path)
    proc = _supervise_direct(run, image, SLEEP_60, 0.5)
    # Act
    proc.communicate(timeout=60)
    # Assert
    assert proc.returncode == 124


def test_deadline_is_recorded_as_a_timeout(tmp_path):
    # Arrange
    _, run, image = _prepared_run(tmp_path)
    proc = _supervise_direct(run, image, SLEEP_60, 0.5)
    # Act
    proc.communicate(timeout=60)
    # Assert
    assert _outcome(run)["exit"]["timed_out"] is True


def test_command_status_passes_through_without_a_deadline_hit(tmp_path):
    # Arrange
    _, run, image = _prepared_run(tmp_path)
    proc = _supervise_direct(
        run, image, [sys.executable, "-c", "raise SystemExit(7)"], 30
    )
    # Act
    proc.communicate(timeout=60)
    # Assert
    assert (proc.returncode, _outcome(run)["exit"]) == (7, {"code": 7})


def test_teed_output_reaches_the_caller(tmp_path):
    # Arrange
    _, run, image = _prepared_run(tmp_path)
    proc = _supervise_direct(run, image, [sys.executable, "-c", "print('out-line')"])
    # Act
    stdout, _ = proc.communicate(timeout=60)
    # Assert
    assert stdout == b"out-line\n"


def test_teed_stderr_is_kept_in_the_run(tmp_path):
    # Arrange
    _, run, image = _prepared_run(tmp_path)
    cmd = [sys.executable, "-c", "import sys; sys.stderr.write('err-line\\n')"]
    proc = _supervise_direct(run, image, cmd)
    # Act
    proc.communicate(timeout=60)
    # Assert
    assert (run / "out" / "stderr.log").read_text() == "err-line\n"


def test_caller_stop_is_attributed_to_the_caller(tmp_path):
    # Arrange
    import signal
    import time

    _, run, image = _prepared_run(tmp_path)
    proc = _supervise_direct(run, image, SLEEP_60)
    deadline = time.monotonic() + 30
    while _outcome(run)["status"] != "running" and time.monotonic() < deadline:
        time.sleep(0.1)
    time.sleep(0.5)
    # Act
    proc.send_signal(signal.SIGTERM)
    proc.communicate(timeout=60)
    # Assert
    assert _outcome(run)["exit"]["stopped_by"] == "caller"


def test_cleanenv_short_flag_takes_no_value(tmp_path):
    # Arrange: apptainer's -e is --cleanenv; the flag after it must be sealed
    argv = ["apptainer", "exec", "-e", "--env", "FLEET_ID=x", "img", "ls"]
    # Act
    out, _ = seal_env_flags(argv, ALLOWED, tmp_path, image="img")
    # Assert
    assert out == ["apptainer", "exec", "-e", "img", "ls"]
