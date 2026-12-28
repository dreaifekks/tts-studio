"""Unit tests for ColabPool VM lifecycle, upload/download retries, and CLI timeout handling."""
import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from colab_fakes import FakeCLI, LoginCLI, digest
from ttsapi.compute.colab import ColabPool, RunState, WaitingForGPU, cli, limits, pool, run as run_module
from ttsapi.compute.colab.cli import AllocationRefused, AllocationUnavailable, CliError
from ttsapi.compute.colab.pool import RATES

@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(run_module, "RETRY_SECONDS", 0)
    now, cli = [1_800_000_000], FakeCLI()
    return ColabPool(tmp_path, cli=cli, clock=lambda: now[0]), cli, now


def test_upload_download(setup, tmp_path, monkeypatch):
    pool, cli, _ = setup
    monkeypatch.setattr(run_module, "CHUNK_BYTES", 7)
    src, dst, got = (tmp_path / name for name in ("local", "remote", "copy"))
    src.write_bytes(bytes(range(26)))
    with pool.start("T4", 30, task_id="transfer") as run:
        run.upload(src, str(dst))
        run.download(str(dst), got)
        assert got.read_bytes() == src.read_bytes()
        assert len([c for c in cli.calls if c[1] == "upload"]) == 4
        expected = dst.read_bytes()
        src.write_bytes(b"changed")
        cli.corrupt = True
        with pytest.raises(IOError, match="sha256"):
            run.upload(src, str(dst))
        assert dst.read_bytes() == expected


@pytest.mark.parametrize("lost_owner", [False, True])
def test_reap(setup, lost_owner):
    pool, cli, now = setup
    run = pool.start("T4", 30, task_id="reap")
    pool.reap()
    assert run.name in cli.vms
    if lost_owner:
        with pool.db() as db:
            db.execute("UPDATE usage SET pid_start=0")
    else:
        now[0] += 1800
    pool.reap()
    pool.reap()
    assert not cli.vms


def test_deadline_and_context_interrupt(setup):
    pool, cli, now = setup
    assert limits(1, 1.15) == (30, 0.25)
    assert limits(1500, 1.15)[0] == 1440
    with pytest.raises(KeyboardInterrupt):
        with pool.start("T4", task_id="interrupt", estimated_minutes=40) as run:
            assert run.deadline - now[0] == 4800
            raise KeyboardInterrupt
    run = pool.start("T4", 30, task_id="limit")
    now[0] += 1800
    with pytest.raises(TimeoutError):
        run.poll()
    assert not cli.vms


def test_poll(setup, tmp_path):
    pool, cli, now = setup
    with pool.start("T4", 60, task_id="poll") as run:
        marker = tmp_path / "rc"
        cli.exec_fails = True
        run.run_background("exit 3", str(marker))
        assert run.poll() == RunState.RUNNING
        now[0] += 299
        assert run.poll() == RunState.RUNNING
        assert not any(c[2] == "pass" for c in cli.calls)
        now[0] += 1
        assert run.poll() == RunState.RUNNING
        assert [c[2] for c in cli.calls].count("pass") == 1
        now[0] += 600
        assert run.poll() == RunState.RUNNING  # missing files but listed
        ep = cli.vms.pop(run.name)
        cli.ps_fails = True
        assert run.poll() == RunState.RUNNING
        cli.ps_fails = False
        (tmp_path / "rc.started").touch()
        assert run.poll() == RunState.RUNNING  # successful download resets timer
        cli.no_download = True
        assert run.poll() == RunState.RUNNING
        now[0] += 899
        assert run.poll() == RunState.RUNNING
        now[0] += 1
        assert run.poll() == RunState.GONE
        cli.vms[run.name] = ep
        cli.no_download = False
        marker.write_text("3")
        assert run.poll() == RunState.FAILED
        marker.write_text("0")
        assert run.poll() == RunState.DONE


def test_selection_and_usage(setup):
    pool, cli, now = setup
    low = pool.register("low@example.invalid")
    rich = pool.register("rich@example.invalid")
    cli.balances.update({low: 0.01, rich: 25})
    cli.refuse.add(rich)
    with pool.start("T4", 30, task_id="pick") as run:
        assert run.account_id == "default"
        assert [c[0] for c in cli.calls if c[1] == "new"] == [rich, "default"]
        cli.balances["default"] -= 0.375
    with pool.db() as db:
        (row,) = db.execute("SELECT * FROM usage").fetchall()
        assert row["actual_units"] == 0.375
        assert row["endpoint"] == run.endpoint
    assert (
        next(a for a in pool.accounts() if a.id == "default").recorded_month_used
        == 0.375
    )
    cli.refuse.add("default")
    with pytest.raises(WaitingForGPU) as exc:
        pool.start("T4", 30, task_id="wait")
    assert exc.value.retry_after == 600
    now[0] += 600
    cli.refuse.clear()
    with pool.start("T4", 30, task_id="retry") as run:
        assert run.account_id == rich


@pytest.mark.parametrize("gpu", ["G4", "A100", "H100"])
def test_approval(setup, gpu):
    pool, cli, _ = setup
    with pytest.raises(PermissionError):
        pool.start(gpu, 30, task_id="approval")
    assert not cli.calls


def test_run_script_passthrough(setup, tmp_path):
    pool, cli, _ = setup
    script = tmp_path / "sample.py"
    script.touch()
    pool.run_script("T4", script, ["--gpu", "0"], task_id="script", estimated_minutes=4)
    (call,) = [c for c in cli.calls if c[1] == "run"]
    args = call[2]
    assert args[args.index("--timeout") :] == (
        "--timeout",
        "0",
        "--",
        script,
        "--gpu",
        "0",
    )
    assert not cli.vms
    with pytest.raises(ValueError, match="--env"):
        pool.run_script(
            "T4", script, ["--env=X"], task_id="script", estimated_minutes=4
        )


def test_retry_unsettled_stop(setup, monkeypatch):
    pool, cli, _ = setup
    run = pool.start("T4", 30, task_id="partial-stop")
    api = cli.api

    def offline(account, action, *args):
        if action == "usage":
            raise CliError("offline")
        return api(account, action, *args)

    monkeypatch.setattr(cli, "api", offline)
    with pytest.raises(CliError):
        run.stop()
    assert not cli.vms
    with pool.db() as db:
        (row,) = db.execute("SELECT stopped,actual_units FROM usage")
        assert row["stopped"] is not None and row["actual_units"] is None
    monkeypatch.setattr(cli, "api", api)
    cli.balances["default"] -= 0.25
    pool.reap()
    run.stop()
    with pool.db() as db:
        assert db.execute("SELECT actual_units FROM usage").fetchone()[0] == 0.25
    assert [c[1] for c in cli.calls].count("release") == 1


def test_wrapped_background_is_idempotent(setup, tmp_path):
    import time

    pool, cli, _ = setup
    with pool.start("T4", 30, task_id="launch") as run:
        marker, output = tmp_path / "done", tmp_path / "result"
        run.run_background(f"echo once >> {output}", str(marker))
        cli.execute(run.account_id, run.name, run.launch, 10)
        for _ in range(100):
            if marker.exists():
                break
            time.sleep(0.01)
        assert run.poll() == RunState.DONE
        assert output.read_text() == "once\n"


def test_control_lifespan_closes_owned_run(setup):
    import asyncio

    pool, cli, _ = setup

    async def serve():
        async with pool.lifespan(interval=0.01):
            pool.start("T4", 30, task_id="lifespan")
            await asyncio.sleep(0.03)
            assert cli.vms

    asyncio.run(serve())
    assert not cli.vms


def test_no_drive_pipeline(setup, tmp_path):
    from ttsapi.compute.colab.job import run_job

    import json

    uploaded, commands, stages = {}, [], []

    class Pipeline:
        def upload(self, local, remote):
            uploaded[remote] = Path(local).read_text()

        def run_background(self, cmd, marker, **kwargs):
            commands.append(cmd)

        def wait(self):
            return RunState.DONE

        def download(self, remote, local, timeout):
            assert remote in commands[-1]
            Path(local).touch()

    data = tmp_path / "library.json"
    data.write_text("{}")
    out = tmp_path / "output.tar"
    result = run_job(
        Pipeline(), {"run_id": "unit-test"}, {"library/library.json": data}, out,
        stages.append,
    )
    assert result == RunState.DONE and out.exists()
    assert [c.split()[4] for c in commands] == ["vm_setup.py", "vm_run.py", "vm_pack.py"]
    assert stages == ["upload", "setup", "run", "download"]
    assert all(
        "/content/job/" + n in uploaded
        for n in ("vm_lib.py", "vm_setup.py", "vm_run.py", "vm_pack.py")
    )
    mirror = json.loads(uploaded["/content/job/job.json"])["inputs"]
    assert mirror.startswith("/content/tts-inputs-")
    assert uploaded[f"{mirror}/library/library.json"] == "{}"


def test_busy_account_does_not_block_next_account(setup):
    pool, cli, _ = setup
    other = pool.register("other@example.invalid")
    cli.balances[other] = 5
    with pool.lock("default"):
        with pool.start("T4", 30, task_id="other") as run:
            assert run.account_id == other


@pytest.mark.parametrize("interruption", ["post-timeout", "worker-timeout", "shutdown"])
def test_uncertain_allocation_recovered_after_backoff(setup, monkeypatch, interruption):
    pool, cli, now = setup
    original = cli.call

    def interrupt(account, action, *args, **kwargs):
        if action == "new":
            if interruption == "shutdown":
                raise CliError("worker exited 125")
            raise AllocationUnavailable(interruption)
        return original(account, action, *args, **kwargs)

    monkeypatch.setattr(cli, "call", interrupt)
    with pytest.raises((WaitingForGPU, CliError)):
        pool.start("T4", 30, task_id="uncertain")
    with pool.db() as db:
        name, closing = db.execute("SELECT name,closing FROM usage").fetchone()
    assert closing
    queries = []
    monkeypatch.setattr(cli, "endpoint", lambda account, name: None)
    api = cli.api

    def recover(account, action, *args):
        if action == "recover":
            queries.append(now[0])
        return api(account, action, *args)

    monkeypatch.setattr(cli, "api", recover)
    now[0] += 9
    pool.reap()
    assert not queries
    now[0] += 1
    pool.reap()
    assert len(queries) == 1
    cli.vms[name] = "late-endpoint"
    now[0] += 60
    pool.reap()
    assert not cli.vms and len(queries) == 2
    with pool.db() as db:
        assert tuple(
            db.execute("SELECT endpoint,actual_units FROM usage").fetchone()
        ) == ("late-endpoint", 0)


def test_recover_expiry_requires_last_successful_lookup(setup, monkeypatch):
    pool, cli, now = setup
    run = pool.start("T4", 30, task_id="unknown")
    cli.vms.clear()
    with pool.db() as db:
        db.execute("UPDATE usage SET endpoint=NULL")
    run.stop()
    now[0] += 599
    pool.reap()
    with pool.db() as db:
        assert db.execute("SELECT count(*) FROM usage").fetchone()[0] == 1
    now[0] += 11
    api = cli.api

    def offline(account, action, *args):
        if action == "recover":
            raise CliError("offline")
        return api(account, action, *args)

    monkeypatch.setattr(cli, "api", offline)
    with pytest.raises(CliError):
        pool.reap()
    with pool.db() as db:
        assert db.execute("SELECT count(*) FROM usage").fetchone()[0] == 1
    monkeypatch.setattr(cli, "api", api)
    pool.reap()
    with pool.db() as db:
        assert db.execute("SELECT count(*) FROM usage").fetchone()[0] == 0


def test_default_dedup_before_authorization(setup, monkeypatch):
    import hashlib

    pool, cli, _ = setup
    digest = hashlib.sha256(b"duplicate@example.invalid").hexdigest()
    api = cli.api
    monkeypatch.setattr(
        cli,
        "api",
        lambda account, action, *args: (
            digest if action == "identity" else api(account, action, *args)
        ),
    )
    pool.accounts()
    with pytest.raises(ValueError, match="这个账号已经在池里"):
        pool.login(" Duplicate@EXAMPLE.INVALID ")
    assert len(pool.accounts()) == 1


def test_concurrent_billing_with_late_debit(setup):
    pool, cli, now = setup
    a = pool.start("T4", 30, task_id="a")
    now[0] += 60
    b = pool.start("L4", 30, task_id="b")
    assert len(cli.vms) == 2
    now[0] += 60
    a.stop()
    b.stop()
    cli.balances["default"] -= 0.4
    now[0] += 299
    pool.reap()
    with pool.db() as db:
        assert db.execute("SELECT SUM(actual_units) FROM usage").fetchone()[0] == 0
    now[0] += 1
    pool.reap()
    pool.reap()
    with pool.db() as db:
        rows = dict(db.execute("SELECT task_id,actual_units FROM usage"))
        assert rows["a"] == pytest.approx(0.4 * 1.15 * 120 / (1.15 * 120 + 1.94 * 60))
        assert sum(rows.values()) == pytest.approx(0.4)
        assert db.execute("SELECT sum(late_checked) FROM usage").fetchone()[0] == 2


def test_lost_upload_ack_and_part_download_retry(setup, tmp_path, monkeypatch):
    pool, cli, now = setup
    monkeypatch.setattr(run_module, "CHUNK_BYTES", 5)
    src, dst, got = (tmp_path / n for n in ("src", "dst", "got"))
    src.write_bytes(b"five-six-seven")
    execute = cli.execute
    lost = []

    def lose_ack(account, name, code, timeout):
        execute(account, name, code, timeout)
        if "Path(prefix).replace(target)" in code:
            lost.append(1)
            if len(lost) == 1:
                raise CliError("ack lost")

    monkeypatch.setattr(cli, "execute", lose_ack)
    transfer = cli.call
    attempts = []

    def flaky(account, action, *args, **kwargs):
        if action in ("download", "upload"):
            now[0] += 105
        if action == "download" and str(args[-2]).endswith("/1"):
            attempts.append(1)
            if len(attempts) == 1:
                raise CliError("connection lost")
        return transfer(account, action, *args, **kwargs)

    monkeypatch.setattr(cli, "call", flaky)
    with pool.start("T4", 60, task_id="transfer") as run:
        run.upload(src, str(dst))
        before = len([c for c in cli.calls if c[2] == "pass"])
        assert before >= 1 and len(lost) == 2
        run.download(str(dst), got)
        assert got.read_bytes() == src.read_bytes() and len(attempts) == 2
        assert len([c for c in cli.calls if c[2] == "pass"]) > before


@pytest.mark.parametrize("exit_mode", ["caught", "uncaught", "explicit-stop"])
def test_failed_download_releases_vm(setup, tmp_path, exit_mode):
    from contextlib import nullcontext

    pool, cli, _ = setup
    src, got = tmp_path / "src", tmp_path / "got"
    src.write_bytes(b"result")
    got.write_bytes(b"previous")
    cli.no_download = True
    with pytest.raises(CliError) if exit_mode == "uncaught" else nullcontext():
        with pool.start("T4", 30, task_id="result") as run:
            if exit_mode == "uncaught":
                run.download(str(src), got)
            else:
                with pytest.raises(CliError):
                    run.download(str(src), got)
                if exit_mode == "explicit-stop":
                    run.stop()
                    assert not cli.vms
    assert not cli.vms and got.read_bytes() == b"previous"
    assert [c[1] for c in cli.calls].count("release") == 1
    assert not (pool.root / f"{run.name}.lock").exists()


@pytest.mark.parametrize("end", ["retry", "deadline", "owner", "stop"])
def test_explicit_retention(setup, tmp_path, end):
    pool, cli, now = setup
    src, got = tmp_path / "src", tmp_path / "got"
    src.write_bytes(b"result")
    cli.no_download = True
    with pytest.raises(CliError):
        with pool.start("T4", 30, task_id="result") as run:
            try:
                run.download(str(src), got)
            except CliError:
                run.keep_for_retry()
                raise
    assert run.name in cli.vms and not got.exists()
    now[0] += 299
    pool.reap()
    assert not any(c[2] == "pass" for c in cli.calls)
    for seconds in (1, 300):
        now[0] += seconds
        pool.reap()
        pool.reap()
    assert sum(c[2] == "pass" for c in cli.calls) == 2
    if end == "retry":
        cli.no_download = False
        with run:
            run.download(*run.pending_result)
        assert got.read_bytes() == b"result"
    elif end == "stop":
        run.stop()
    else:
        if end == "deadline":
            now[0] = run.deadline
        else:
            with pool.db() as db:
                db.execute("UPDATE usage SET pid_start=0")
        pool.reap()
    assert not cli.vms
    now[0] += 300
    pool.reap()
    assert sum(c[2] == "pass" for c in cli.calls) == 2


def test_lifespan_recovers_after_unexpected_exception(setup, monkeypatch, caplog):
    import asyncio
    import threading

    pool, cli, _ = setup
    next_tick = threading.Event()
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise OSError("temporarily missing CLI")
        next_tick.set()

    monkeypatch.setattr(pool, "reap", flaky)

    async def serve():
        async with pool.lifespan(interval=0.01):
            assert await asyncio.to_thread(next_tick.wait, 2)

    asyncio.run(serve())
    assert len(calls) > 1 and "Colab maintenance failed" in caplog.text


def test_migrate_old_active_ledger(setup):
    pool, cli, now = setup
    run = pool.start("T4", 30, task_id="legacy")
    with pool.db() as db:
        db.execute(
            "CREATE UNIQUE INDEX one_vm_per_account ON usage(account) WHERE stopped IS NULL"
        )
        db.execute("DROP TABLE meter")
        for col in ["allocated", "recover_after", "late_checked"]:
            db.execute(f"ALTER TABLE usage DROP COLUMN {col}")
    pool = ColabPool(pool.root, cli=cli, clock=lambda: now[0])
    now[0] += 60
    cli.balances["default"] -= 0.2
    pool.stop("default", run.name)
    with pool.db() as db:
        assert db.execute("SELECT actual_units FROM usage").fetchone()[
            0
        ] == pytest.approx(0.2)
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='one_vm_per_account'"
        ).fetchone()


def test_non_posix_import():
    import subprocess
    import sys

    subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.modules['fcntl']=None; import ttsapi.compute.colab",
        ],
        check=True,
    )



def test_cli_request_timeout_and_safe_error_classification(tmp_path, monkeypatch):
    import subprocess
    from ttsapi.compute.colab.cli import ColabCLI

    cli = ColabCLI(tmp_path, "unused")
    _, env = cli.command("default", "exec", ())
    assert env["REQUEST_TIMEOUT"] == "30"

    # Rich-wrapped HTTP 503 with signed URL split across lines must never leak any URL/signature tail.
    rich_503 = (
        "HTTPError: 503 Server Error: Service Unavailable for url:\n"
        "https://proxy.example/api/kernels?colab-runtime-proxy-token=AAA_PART1\n"
        "BBB_WRAPPED_SIGNATURE_TAIL_999\n"
    )
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(["worker"], 1, "", rich_503)
    )
    with pytest.raises(CliError) as exc:
        cli.call("default", "exec", "-s", "vm1")
    assert str(exc.value) == "colab exec exited 1 (HTTP 503)"
    for leaked in ("AAA_PART1", "BBB_WRAPPED_SIGNATURE_TAIL_999", "https://"):
        assert leaked not in str(exc.value)

    def raise_timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(
            cmd=["worker"],
            timeout=90,
            stderr=b"RuntimeError: Connection was lost at https://proxy.example/k?token=SECRET123\n",
        )

    monkeypatch.setattr(subprocess, "run", raise_timeout)
    with pytest.raises(CliError) as exc:
        cli.call("default", "exec", "-s", "vm1")
    assert str(exc.value) == "exec timed out (kernel connection lost)"
    assert "SECRET123" not in str(exc.value)

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            ["worker"],
            1,
            "",
            "TimeoutError: Timeout waiting for output: no message for 30s.\n--timeout to allow longer silences.\n",
        ),
    )
    with pytest.raises(CliError) as exc:
        cli.call("default", "exec", "-s", "vm1")
    assert str(exc.value) == "colab exec exited 1 (kernel execution timed out)"

    # FileNotFoundError from colab contents API must map to a fixed label without leaking remote paths.
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(
            ["worker"],
            1,
            "",
            "[colab] Download failed: File or directory not found: /content/secret/user_file.bin\n",
        ),
    )
    with pytest.raises(CliError) as exc:
        cli.call("default", "download", "-s", "vm1", "/content/secret/user_file.bin", "/tmp/out")
    assert str(exc.value) == "colab download exited 1 (remote file not found)"
    assert "/content/secret/user_file.bin" not in str(exc.value)

    # Unknown stderr text must not be echoed into CliError at all.
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(["worker"], 1, "", "RAW_UNCLASSIFIED_SECRET_XYZ\n"),
    )
    with pytest.raises(CliError) as exc:
        cli.call("default", "exec", "-s", "vm1")
    assert str(exc.value) == "colab exec exited 1"
    assert "RAW_UNCLASSIFIED_SECRET_XYZ" not in str(exc.value)


def test_execute_restarts_kernel_only_for_replayable_upload(setup, tmp_path, monkeypatch):
    pool, cli, _ = setup
    restarts = []
    monkeypatch.setattr(
        cli, "restart_kernel", lambda account, name, timeout=30: restarts.append((account, name)),
        raising=False,
    )

    # 1. Plain execute and run_background (setup/run/pack) must never auto-restart the kernel.
    plain_attempts = []
    orig_exec = cli.execute

    def always_fail(account, name, code, timeout):
        plain_attempts.append(code)
        raise CliError("exec timed out")

    monkeypatch.setattr(cli, "execute", always_fail)
    with pool.start("T4", 30, task_id="no-restart") as run:
        with pytest.raises(CliError):
            run.execute("print(1)")
        assert len(plain_attempts) == 3 and restarts == []
        run.run_background("echo hi", str(tmp_path / "bg.exit"))
        assert len(plain_attempts) == 6 and restarts == []

        # 2. Replayable upload merge step restarts kernel before final attempt and recovers.
        merge_attempts = []

        def flaky_merge(account, name, code, timeout):
            if "Path(prefix).replace(target)" in code:
                merge_attempts.append(code)
                if len(merge_attempts) < 3:
                    raise CliError("exec timed out")
            return orig_exec(account, name, code, timeout)

        monkeypatch.setattr(cli, "execute", flaky_merge)
        src, dst = tmp_path / "in.bin", tmp_path / "out.bin"
        src.write_bytes(b"payload")
        run.upload(src, str(dst))
        assert dst.read_bytes() == b"payload"
        assert len(merge_attempts) == 3
        assert restarts == [("default", run.name)]


def test_upload_retries_transient_chunk_failure(setup, tmp_path, monkeypatch):
    pool, cli, _ = setup
    monkeypatch.setattr(run_module, "CHUNK_BYTES", 5)
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.write_bytes(b"hello-world")
    original = cli.call
    failed = []

    def flaky_upload(account, action, *args, **kwargs):
        if action == "upload" and str(args[-1]).endswith(".1") and not failed:
            failed.append(1)
            raise CliError("transient put error")
        return original(account, action, *args, **kwargs)

    monkeypatch.setattr(cli, "call", flaky_upload)
    with pool.start("T4", 30, task_id="upload-retry") as run:
        run.upload(src, str(dst))
    assert len(failed) == 1
    assert dst.read_bytes() == b"hello-world"
