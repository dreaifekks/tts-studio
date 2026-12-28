"""Unit tests for Colab account login, relogin, cancellation, and probe disabling."""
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




@pytest.mark.skipif(sys.platform != "darwin", reason="macOS 钥匙串")
def test_mac_cli_home_finds_login_keychain(tmp_path):
    """CLI 子进程的 HOME 是账号目录：Security 框架在这个 HOME 里也要找到本机用户的登录钥匙串（存凭据要默认钥匙串，
    读和删要它在搜索列表里），不然存凭据时弹「Keychain Not Found」。只看钥匙串设置，不读写任何条目。"""
    import subprocess

    from ttsapi.compute.colab.cli import ColabCLI

    login = str(Path.home() / "Library/Keychains/login.keychain-db")
    cli = ColabCLI(tmp_path, "unused")
    for _ in range(2):  # 第二次已经设好了
        _, env = cli.command("probe", "ps", ())

    def security(verb):
        out = subprocess.run(["/usr/bin/security", verb], env=env, capture_output=True, text=True, check=True)
        return [line.strip().strip('"') for line in out.stdout.splitlines()]

    assert env["HOME"] == str(tmp_path / "colab/probe")
    assert security("default-keychain") == [login]
    assert login in security("list-keychains")


def test_linux_cli_home_has_no_keychain_prefs(tmp_path, monkeypatch):
    from ttsapi.compute.colab.cli import ColabCLI

    monkeypatch.setattr("sys.platform", "linux")
    ColabCLI(tmp_path, "unused").command("probe", "ps", ())
    assert not (tmp_path / "colab/probe/Library").exists()


def test_long_script_allows_another_vm(setup, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    pool, cli, _ = setup
    entered, finish = Event(), Event()
    original = cli.call

    def wait_script(account, action, *args, **kw):
        result = original(account, action, *args, **kw)
        if action == "run":
            entered.set()
            assert finish.wait(3)
        return result

    monkeypatch.setattr(cli, "call", wait_script)
    script = tmp_path / "task.py"
    script.touch()
    with ThreadPoolExecutor(max_workers=1) as executor:
        fut = executor.submit(
            pool.run_script, "T4", script, task_id="long", estimated_minutes=5
        )
        try:
            assert entered.wait(3)
            with pool.start("L4", 30, task_id="parallel"):
                assert len(cli.vms) == 2
        finally:
            finish.set()
        fut.result()
    assert not cli.vms


def test_late_debit_adds_to_immediate_charge(setup):
    pool, cli, now = setup
    old = pool.start("T4", 30, task_id="first")
    now[0] += 120
    cli.balances["default"] -= 0.1
    old.stop()
    later = pool.start("L4", 30, task_id="second")
    now[0] += 301
    cli.balances["default"] -= 0.3
    pool.reap()
    later.stop()
    with pool.db() as db:
        costs = dict(db.execute("SELECT task_id, actual_units FROM usage"))
    assert costs["first"] > 0.1 and costs["second"] > 0
    assert sum(costs.values()) == pytest.approx(0.4)


@pytest.mark.parametrize("retry_gpu", [None, "L4"])
def test_unconfirmed_attempt_does_not_block_task(setup, monkeypatch, retry_gpu):
    pool, cli, now = setup
    other = pool.register("fallback@example.invalid")
    cli.balances[other] = 0 if retry_gpu else 5
    call = cli.call
    attempts = []

    def allocate(account, action, *args, **kw):
        if action == "new":
            attempts.append((account, args[1]))
            if len(attempts) == 1:
                raise AllocationUnavailable("POST result unknown")
        return call(account, action, *args, **kw)

    monkeypatch.setattr(cli, "call", allocate)
    if retry_gpu:
        with pytest.raises(WaitingForGPU):
            pool.start("T4", 30, task_id="same-task")
    with pool.start(retry_gpu or "T4", 30, task_id="same-task") as run:
        assert run.account_id == ("default" if retry_gpu else other)
        first_account, first_name = attempts[0]
        assert first_account == "default" and first_name != run.name
        with pool.db() as db:
            row = db.execute(
                "SELECT * FROM usage WHERE name=?", (first_name,)
            ).fetchone()
            assert row["closing"] and row["endpoint"] is None
        assert (pool.root / f"{first_name}.lock").exists()
        cli.vms[first_name] = "late-endpoint"
        now[0] += 11
        pool.reap()
        assert set(cli.vms) == {run.name}
        assert not (pool.root / f"{first_name}.lock").exists()
    assert not cli.vms


def test_refresh_existing_login(setup, monkeypatch):
    pool, cli, _ = setup
    email = "account@example.invalid"
    account = pool.register(email, "my label")
    authorized = []
    monkeypatch.setattr(cli, "authorize", authorized.append, raising=False)
    assert pool.login(email.upper()) == account
    assert authorized == [account] and not cli.calls
    with pool.db() as db:
        (row,) = db.execute(
            "SELECT label, enabled FROM accounts WHERE id=?", (account,)
        )
        assert tuple(row) == ("my label", 1)


@pytest.mark.parametrize(("rate", "expected"), [(100 * 1024 * 1024, 300), (1, 828)])
def test_upload_merge_timeout(setup, tmp_path, monkeypatch, rate, expected):
    pool, cli, _ = setup
    monkeypatch.setattr(run_module, "MERGE_BYTES_PER_SECOND", rate)
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.write_bytes(bytes(256))
    with pool.start("T4", 30, task_id="upload") as run:
        run.upload(src, str(dst))
    (merge,) = [
        call
        for call in cli.calls
        if call[1] == "exec" and "Path(prefix).replace" in call[2]
    ]
    assert merge[3] == expected and dst.read_bytes() == src.read_bytes()


def test_old_terminal_lock_cleanup(setup):
    pool, cli, _ = setup
    with pool.start("T4", 30, task_id="old") as run:
        job_lock = pool.root / f"{run.name}.lock"
        assert job_lock.exists()
    job_lock.touch()  # previous core version left this terminal UUID behind
    unrelated = pool.root / ("f" * 32 + ".lock")
    unrelated.touch()
    pool.reap()
    assert (
        not job_lock.exists()
        and unrelated.exists()
        and (pool.root / "default.lock").exists()
    )


def test_caught_error_retained_for_one_handoff(setup, tmp_path):
    pool, cli, _ = setup
    src, dest = tmp_path / "src", tmp_path / "dest"
    src.write_bytes(b"result")
    cli.no_download = True
    with pool.start("T4", 30, task_id="retry") as run:
        with pytest.raises(CliError):
            run.download(str(src), dest)
        run.keep_for_retry()
    assert run.name in cli.vms
    with pytest.raises(CliError):
        with run:
            run.download(*run.pending_result)
    assert not cli.vms


def test_failed_relogin_preserves_account(setup, monkeypatch):
    pool, cli, _ = setup
    email = "existing@example.invalid"
    account = pool.register(email, "existing label")

    def wrong_identity(selected):
        assert selected == account
        raise CliError("verified identity differs")

    monkeypatch.setattr(cli, "authorize", wrong_identity, raising=False)
    with pytest.raises(CliError):
        pool.login(email, "replacement")
    with pool.db() as db:
        (row,) = db.execute("SELECT label,enabled FROM accounts WHERE id=?", (account,))
        assert tuple(row) == ("existing label", 1)


def test_retry_retention_expires_and_settles(setup, tmp_path):
    pool, cli, now = setup
    src = tmp_path / "source"
    src.write_bytes(b"result")
    cli.no_download = True
    with pool.start("T4", 120, task_id="retained") as run:
        now[0] += 600
        with pytest.raises(CliError):
            run.download(str(src), tmp_path / "result")
        run.keep_for_retry()
    now[0] += 1799
    pool.reap()
    assert run.name in cli.vms
    now[0] += 2
    assert now[0] < run.deadline
    cli.balances["default"] -= 0.2
    pool.reap()
    pool.reap()
    assert not cli.vms
    assert sum(c[1] == "release" for c in cli.calls) == 1
    with pool.db() as db:
        row = db.execute(
            "SELECT stopped,actual_units FROM usage WHERE name=?", (run.name,)
        ).fetchone()
        assert row["stopped"] == now[0] and row["actual_units"] == pytest.approx(0.2)


@pytest.fixture
def login_pool(tmp_path):
    cli = LoginCLI(tmp_path)
    cli.balances[digest(cli.email)] = 5
    return ColabPool(tmp_path / "pool", cli=cli, clock=lambda: 1_800_000_000), cli


def finish(pool, login):
    login.thread.join(10)
    assert not login.thread.is_alive()
    return pool.login_status(login.id)


def test_login_paste_code_registers_and_probes(login_pool):
    pool, cli = login_pool
    login = pool.begin_login()
    assert login.auth_url == "https://accounts.google.com/o/oauth2/auth?fake=1"
    assert pool.login_status(login.id).state == "waiting" and not cli.saved.exists()
    pool.submit_code(login.id, " good \n")
    with pytest.raises(ValueError):
        pool.submit_code(login.id, "good")                          # 只能交一次
    st = finish(pool, login)
    account = digest(cli.email)
    assert (st.state, st.account, st.added, st.error) == ("done", account, True, None)
    assert cli.saved.read_text() == cli.email                       # 核对邮箱后才 commit、写凭据
    a = pool.account(account, refresh=False)
    assert (a.label, a.email, a.disabled, a.balance) == (cli.email, cli.email, False, 5)
    # 新账号：有报价、非高费率的卡各试开一次就释放
    assert sorted(c[2][3] for c in cli.calls if c[1] == "new" and c[0] == account) == ["L4", "T4"]
    assert not cli.vms
    assert not (pool.root / "colab" / cli.slots[0]).exists()       # 临时 HOME 删掉


def test_login_bad_code_and_timeout(login_pool, monkeypatch):
    pool, cli = login_pool
    login = pool.begin_login("x")
    pool.submit_code(login.id, "wrong")
    st = finish(pool, login)
    assert st.state == "failed" and "invalid_grant" in st.error and not cli.saved.exists()
    assert pool.accounts() == [a for a in pool.accounts() if a.id == "default"]
    from ttsapi.compute.colab import pool as pool_module
    monkeypatch.setattr(pool_module, "LOGIN_TIMEOUT", 0.3)
    login = pool.begin_login()
    st = finish(pool, login)                                        # 一直没交授权码
    assert (st.state, st.error) == ("failed", "授权超时，重新添加")


def test_login_rejects_default_and_relogin_keeps_label(login_pool, monkeypatch):
    pool, cli = login_pool
    account = digest(cli.email)
    monkeypatch.setattr(pool, "_default_identity", lambda: account)
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    st = finish(pool, login)
    assert st.state == "failed" and "默认账号" in st.error and not cli.saved.exists()
    # 默认账号停用过：用同一个 Google 账号登录就重新启用（不另存凭据）
    pool.disable("default")
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    st = finish(pool, login)
    assert (st.state, st.account, st.added) == ("done", "default", False) and not cli.saved.exists()
    assert not pool.account("default", refresh=False).disabled
    monkeypatch.undo()
    pool.register(cli.email, "我的号")
    pool.disable(account)
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    st = finish(pool, login)
    assert (st.state, st.added) == ("done", False)
    a = pool.account(account, refresh=False)
    assert (a.label, a.disabled) == ("我的号", False)               # 停用的账号重新登录就恢复，沿用原来的名字
    assert not [c for c in cli.calls if c[1] == "new"]              # 已有账号不再试卡
    # Previously removed account logged in again counts as added.
    pool.remove(account)
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    st = finish(pool, login)
    assert (st.state, st.added) == ("done", True)


def test_accounts_disabled_and_default_not_logged_in(setup, monkeypatch):
    pool, cli, _ = setup
    other = pool.register("o@example.invalid")
    cli.balances[other] = 3
    pool.disable(other)
    assert [a.id for a in pool.accounts()] == ["default"]
    listed = {a.id: a for a in pool.accounts(include_disabled=True)}
    assert listed[other].disabled and listed[other].balance is None and not listed["default"].disabled
    with pytest.raises(KeyError):
        pool.account("nope")
    # 本机 colab CLI 没登录：默认账号不列出来
    from ttsapi.compute.colab.cli import LoginRequired

    asked = []

    def not_logged_in(account, action, *args):
        if action == "identity":
            asked.append(account)
            raise LoginRequired("x")
        return FakeCLI.api(cli, account, action, *args)
    monkeypatch.setattr(cli, "api", not_logged_in)
    fresh = ColabPool(pool.root / "fresh", cli=cli, clock=pool.clock)
    assert fresh.accounts() == [] and all(t.account_count == 0 for t in fresh.gpu_types())
    assert asked == ["default"]                                      # 10 分钟内不再起子进程查


# ---------------------------------------------------------------- 做完先别关（keep_minutes）



def test_cancel_login_before_commit_and_after_done(login_pool, tmp_path):
    """cancel_login terminates an in-flight login before commit, removes newly added accounts, and keeps existing ones."""
    import threading
    import time
    pool, cli = login_pool
    account = digest(cli.email)
    # 1. Cancel before code submission: process killed, slot removed, nothing added.
    login = pool.begin_login()
    pool.cancel_login(login.id)
    assert pool.login_status(login.id).state == "failed"
    assert not cli.saved.exists() and not (pool.root / "colab" / login.slot).exists()
    with pytest.raises(ValueError):
        pool.submit_code(login.id, "good")
    # 2. Cancel after code submission while the subprocess is still verifying (before commit).
    slow_script = tmp_path / "slow_login.py"
    marker = tmp_path / "code_received"
    slow_script.write_text(
        "import pathlib, sys, time\n"
        "sys.stderr.write('https://accounts.google.com/o/oauth2/auth?slow=1\\n')\n"
        "sys.stderr.flush()\n"
        "sys.stdin.readline()\n"
        f"pathlib.Path({str(marker)!r}).write_text('ok')\n"
        "time.sleep(30)\n"
    )
    orig_script = cli.script
    cli.script = slow_script
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    for _ in range(100):
        if marker.exists():
            break
        time.sleep(0.02)
    assert marker.exists()
    pool.cancel_login(login.id)
    assert pool.login_status(login.id).state == "failed"
    assert account not in [a.id for a in pool.accounts(include_disabled=True)]
    assert not [c for c in cli.calls if c[1] == "new"]
    cli.script = orig_script
    # 3. Cancel after done for a newly added account (while probe is opening): stops probe and removes account.
    opening, release = threading.Event(), threading.Event()
    orig_call = cli.call

    def slow_new(acct, action, *args, **kw):
        if action == "new":
            opening.set()
            release.wait(5)
        return orig_call(acct, action, *args, **kw)
    cli.call = slow_new
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    assert opening.wait(5)
    assert pool.login_status(login.id).added is True
    threading.Timer(0.2, release.set).start()
    pool.cancel_login(login.id)
    pool.cancel_login(login.id)  # idempotent
    login.thread.join(5)
    assert not cli.vms and account not in [a.id for a in pool.accounts(include_disabled=True)]
    cli.call = orig_call
    # 4. Cancel after done for an existing account (added=False): keeps the account untouched.
    pool.register(cli.email, "已有号")
    cli.calls.clear()
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    st = finish(pool, login)
    assert st.state == "done" and st.added is False
    pool.cancel_login(login.id)
    assert not pool.account(account, refresh=False).disabled
    assert not [c for c in cli.calls if c[1] == "forget"]
    # 5. Unknown login_id is a no-op.
    pool.cancel_login("unknown")


def test_remove_waits_for_reaper_retry_after_probe_release_failure(login_pool):
    """When the probe's first release fails, remove waits until reap() confirms release in the ledger before forget."""
    import threading
    pool, cli = login_pool
    account = digest(cli.email)
    release_failed = threading.Event()
    orig_call = cli.call
    release_attempts = []

    def fail_first_release(acct, action, *args, **kw):
        if action == "release":
            release_attempts.append(acct)
            if len(release_attempts) == 1:
                release_failed.set()
                raise CliError("transient release error")
        return orig_call(acct, action, *args, **kw)
    cli.call = fail_first_release
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    assert release_failed.wait(5)
    login.thread.join(5)
    # Probe thread already exited, but the VM is still unreleased in the ledger.
    assert not pool.probing and cli.vms
    removed = threading.Event()
    errors = []

    def do_remove():
        try:
            pool.remove(account)
        except Exception as exc:
            errors.append(exc)
        finally:
            removed.set()

    t = threading.Thread(target=do_remove)
    t.start()
    # remove must stay waiting rather than failing immediately with 409.
    assert not removed.wait(0.25)
    assert not [c for c in cli.calls if c[1] == "forget"]
    # Reaper retries release and succeeds; remove then deletes credentials and removes the account.
    pool.reap()
    t.join(5)
    assert not errors and not cli.vms
    assert [c[1] for c in cli.calls if c[1] in ("release", "forget")] == ["release", "forget"]
    assert account not in [a.id for a in pool.accounts(include_disabled=True)]


def test_remove_probe_wait_timeout_keeps_credentials(login_pool, monkeypatch):
    """If the probe VM is not released before PROBE_WAIT, remove raises ValueError and keeps credentials for reaping."""
    from ttsapi.compute.colab import pool as pool_module
    pool, cli = login_pool
    account = digest(cli.email)
    monkeypatch.setattr(pool_module, "PROBE_WAIT", 0.25)
    orig_call = cli.call
    block_release = [True]

    def failing_release(acct, action, *args, **kw):
        if action == "release" and block_release[0]:
            raise CliError("still failing")
        return orig_call(acct, action, *args, **kw)
    cli.call = failing_release
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    login.thread.join(5)
    assert cli.vms
    with pytest.raises(ValueError, match="试开的卡还没释放完"):
        pool.remove(account)
    # Credentials are still intact and the account remains disabled so reap() can still release the VM.
    assert not [c for c in cli.calls if c[1] == "forget"]
    assert pool.account(account, refresh=False).disabled
    block_release[0] = False
    pool.reap()
    assert not cli.vms
    pool.remove(account)
    assert account not in [a.id for a in pool.accounts(include_disabled=True)]


def test_cancel_login_during_default_identity_check_prevents_commit_and_revive(login_pool, monkeypatch):
    """Cancelling while _default_identity() is running must neither save credentials nor revive a disabled account."""
    import threading
    pool, cli = login_pool
    account = digest(cli.email)
    # 1. Existing disabled account: cancel during _default_identity() must not commit or re-enable it.
    pool.register(cli.email, "停用号")
    pool.disable(account)
    checking, proceed = threading.Event(), threading.Event()

    def slow_identity_none():
        checking.set()
        proceed.wait(5)
        return None
    monkeypatch.setattr(pool, "_default_identity", slow_identity_none)
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    assert checking.wait(5)
    cancel_thread = threading.Thread(target=pool.cancel_login, args=(login.id,))
    cancel_thread.start()
    while not login.cancelled:
        threading.Event().wait(0.01)
    proceed.set()
    cancel_thread.join(5)
    assert pool.login_status(login.id).state == "failed"
    assert not cli.saved.exists()
    assert pool.account(account, refresh=False).disabled
    # 2. Disabled default account: cancel during _default_identity() must not revive default.
    pool.disable("default")
    checking.clear()
    proceed.clear()

    def slow_identity_match():
        checking.set()
        proceed.wait(5)
        return account
    monkeypatch.setattr(pool, "_default_identity", slow_identity_match)
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    assert checking.wait(5)
    cancel_thread = threading.Thread(target=pool.cancel_login, args=(login.id,))
    cancel_thread.start()
    while not login.cancelled:
        threading.Event().wait(0.01)
    proceed.set()
    cancel_thread.join(5)
    assert pool.login_status(login.id).state == "failed"
    assert pool.account("default", refresh=False).disabled


def test_probe_exits_on_disable_and_does_not_query_other_accounts(login_pool, monkeypatch):
    """Single-account probing queries only that account and exits immediately once disabled, so remove() does not time out."""
    import threading
    from ttsapi.compute.colab import pool as pool_module
    pool, cli = login_pool
    account = digest(cli.email)
    other = pool.register("other@example.invalid", "别的号")
    cli.balances[other] = 50
    monkeypatch.setattr(pool_module, "PROBE_WAIT", 0.35)
    other_usage_calls = []
    orig_api = cli.api

    def slow_other_usage(acct, action, *args):
        if acct == other and action == "usage":
            other_usage_calls.append(acct)
            threading.Event().wait(1.0)
        return orig_api(acct, action, *args)
    cli.api = slow_other_usage
    opening, release = threading.Event(), threading.Event()
    orig_call = cli.call

    def slow_new(acct, action, *args, **kw):
        if action == "new":
            opening.set()
            release.wait(5)
        return orig_call(acct, action, *args, **kw)
    cli.call = slow_new
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    assert opening.wait(5)
    threading.Timer(0.1, release.set).start()
    pool.remove(account)
    login.thread.join(5)
    assert not cli.vms and not pool.probing
    assert other_usage_calls == []
    assert sum(c[1] == "new" for c in cli.calls) == 1
    assert account not in [a.id for a in pool.accounts(include_disabled=True)]


def test_probe_skips_locked_usage_after_disable_during_candidate_check(login_pool, monkeypatch):
    """If the account is disabled during candidate balance check, _allocate skips the locked usage call and remove() completes."""
    import threading
    from ttsapi.compute.colab import pool as pool_module
    pool, cli = login_pool
    account = digest(cli.email)
    monkeypatch.setattr(pool_module, "PROBE_WAIT", 0.35)
    in_candidate_usage, resume_usage = threading.Event(), threading.Event()
    usage_calls = []
    orig_api = cli.api

    def tracked_usage(acct, action, *args):
        if acct == account and action == "usage":
            usage_calls.append(len(usage_calls) + 1)
            if len(usage_calls) == 2:
                # 1st call is _probe's GPU list; 2nd is accounts(only_account=account) inside _allocate.
                in_candidate_usage.set()
                resume_usage.wait(5)
            elif len(usage_calls) >= 3:
                # 3rd call would be the locked _usage inside _allocate; slow it so skipping it is required.
                threading.Event().wait(1.0)
        return orig_api(acct, action, *args)
    cli.api = tracked_usage
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    assert in_candidate_usage.wait(5)
    errors = []

    def do_remove():
        try:
            pool.remove(account)
        except Exception as exc:
            errors.append(exc)

    remover = threading.Thread(target=do_remove)
    remover.start()
    while pool._enabled(account):
        threading.Event().wait(0.01)
    resume_usage.set()
    remover.join(5)
    login.thread.join(5)
    assert not errors
    assert len(usage_calls) == 2
    assert not cli.vms and not pool.probing
    assert account not in [a.id for a in pool.accounts(include_disabled=True)]
