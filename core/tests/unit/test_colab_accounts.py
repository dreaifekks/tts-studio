"""Unit tests for Colab idle VM reuse, adoption, monthly usage, and account removal."""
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



@pytest.fixture
def login_pool(tmp_path):
    cli = LoginCLI(tmp_path)
    cli.balances[digest(cli.email)] = 5
    return ColabPool(tmp_path / "pool", cli=cli, clock=lambda: 1_800_000_000), cli


def finish(pool, login):
    login.thread.join(10)
    assert not login.thread.is_alive()
    return pool.login_status(login.id)



def test_keep_idle_then_next_task_adopts(setup):
    pool, cli, now = setup
    with pool.start("T4", task_id="first", estimated_minutes=10) as run:
        assert run.keep_idle(10)
    assert run.name in cli.vms and pool.idle_vms() == {"T4": 1}
    assert pool.idle_vms().get("L4") is None
    now[0] += 120
    with pool.start("T4", task_id="second", estimated_minutes=20) as again:
        assert (again.name, again.reused) == (run.name, True)
        assert again.deadline == now[0] + 40 * 60
        assert pool.idle_vms() == {}
    assert sum(c[1] == "new" for c in cli.calls) == 1 and not cli.vms
    with pool.db() as db:
        assert db.execute("SELECT task_id FROM usage WHERE name=?", (run.name,)).fetchone()[0] == "second"


def test_keep_idle_expires_and_other_gpu_does_not_adopt(setup):
    pool, cli, now = setup
    with pool.start("T4", task_id="first", estimated_minutes=10) as run:
        run.keep_idle(10)
    with pool.start("L4", task_id="other", estimated_minutes=10) as l4:
        assert l4.name != run.name and not l4.reused
    now[0] += 301
    pool.reap()                                                      # 留着期间照常保活
    assert run.name in cli.vms and any(c[1] == "exec" and c[2] == "pass" for c in cli.calls)
    now[0] += 300
    cli.balances["default"] -= 0.2
    pool.reap()
    assert run.name not in cli.vms and pool.idle_vms() == {}


def test_keep_idle_skipped_near_deadline(setup):
    pool, cli, now = setup
    with pool.start("T4", 30, task_id="short") as run:
        now[0] = run.deadline - 30
        assert run.keep_idle(10) is False
    assert not cli.vms


def test_usage_monthly(setup):
    pool, cli, now = setup
    with pool.start("T4", task_id="a", estimated_minutes=10):
        cli.balances["default"] -= 0.3
    with pool.db() as db:
        db.execute("UPDATE usage SET actual_units=0.3")
    (m,) = pool.usage_monthly()
    assert m["by_account"] == {"default": 0.3} and len(m["month"]) == 7


def test_adopt_checks_fresh_balance_remaining_life_and_owner(setup):
    pool, cli, now = setup
    other = pool.register("other@example.invalid")
    cli.balances[other] = 5
    with pool.start("T4", task_id="first", estimated_minutes=10) as run:
        assert run.account_id == "default"
        run.keep_idle(10)
    cli.balances["default"] = 0.1                                   # 上一个任务花光了：不接手，开别的账号的新卡
    with pool.start("T4", task_id="second", estimated_minutes=10) as fresh:
        assert not fresh.reused and fresh.account_id == other
    cli.balances["default"] = 10
    with pool.db() as db:                                            # 开机快满 24 小时：剩下的不够这次
        db.execute("UPDATE usage SET started=? WHERE name=?", (now[0] - 1430 * 60, run.name))
    with pool.start("T4", task_id="third", estimated_minutes=30) as fresh:
        assert not fresh.reused
    with pool.db() as db:
        db.execute("UPDATE usage SET started=? WHERE name=?", (now[0] - 60, run.name))
    again = pool.start("T4", task_id="fourth", estimated_minutes=10)
    assert again.reused and again.name == run.name
    run.stop()                                                       # 旧任务的句柄：已被接手，不释放
    assert run.name in cli.vms
    again.stop()
    assert run.name not in cli.vms


# ---------------------------------------------------------------- 第 2 轮审查：回收、停用、剩余时长、关停时的试卡

def test_reap_rechecks_under_vm_lock_after_adoption(setup, monkeypatch):
    """回收器读到旧时限后、关之前，这台被新任务接手、时限延长：在 VM 锁里按现在的记录判，不关。"""
    pool, cli, now = setup
    with pool.start("T4", 30, task_id="first") as run:
        run.keep_idle(60)
    adopted, real = [], pool._owner_alive

    def adopt_meanwhile(row):
        if row["name"] == run.name and not adopted:
            adopted.append(pool.start("T4", task_id="second", estimated_minutes=20))
            now[0] = run.deadline + 1                                 # 旧时限在回收器忙别的行时过了
        return real(row)
    monkeypatch.setattr(pool, "_owner_alive", adopt_meanwhile)
    pool.reap()
    assert adopted[0].reused and run.name in cli.vms
    adopted[0].stop()
    assert not cli.vms


def test_disabled_account_idle_vm_released_and_not_adopted(setup):
    pool, cli, now = setup
    other = pool.register("o@example.invalid")
    cli.balances[other] = 50
    with pool.start("T4", task_id="a", estimated_minutes=10) as run:
        assert run.account_id == other
        run.keep_idle(10)
    with pool.db() as db:                                            # 接手的原子更新里查 enabled
        db.execute("UPDATE accounts SET enabled=0 WHERE id=?", (other,))
    with pool.start("T4", task_id="b", estimated_minutes=10) as fresh:
        assert not fresh.reused and fresh.account_id == "default"
    with pool.db() as db:
        db.execute("UPDATE accounts SET enabled=1 WHERE id=?", (other,))
    pool.disable(other)                                              # 停用时它留着的 VM 马上释放
    assert run.name not in cli.vms and pool.idle_vms() == {}


def test_remove_account(setup):
    """移除：留着的 VM 释放、结算；删 core 写的凭据（worker.py forget）和这个账号的配置目录；不再列出；账本行保留
    （本月合计照算，名字还查得到），之后不再查它的余额回补结算；重新登录（register）就回来。"""
    pool, cli, now = setup
    other = pool.register("o@example.invalid", "备用号")
    cli.balances[other] = 50
    with pool.start("T4", task_id="a", estimated_minutes=10) as run:
        assert run.account_id == other
        run.keep_idle(10)
    home = pool.root / "colab" / other
    (home / ".config/colab-cli").mkdir(parents=True)
    pool.remove(other)
    assert run.name not in cli.vms and pool.idle_vms() == {}
    assert [c[0] for c in cli.calls if c[1] == "forget"] == [other] and not home.exists()
    assert [a.id for a in pool.accounts(include_disabled=True)] == ["default"]
    with pytest.raises(KeyError):
        pool.account(other)
    with pytest.raises(KeyError):
        pool.enable(other)                                           # 移除了的要重新登录
    with pool.db() as db:
        db.execute("UPDATE usage SET actual_units=0.3 WHERE account=?", (other,))
    assert pool.month_used() == pytest.approx(0.3) and pool.labels()[other] == "备用号"
    del cli.balances[other]                                          # 凭据没了：查余额会失败
    now[0] += 600
    pool.reap()                                                      # 不再给它回补结算
    pool.register("o@example.invalid")
    assert not pool.account(other, refresh=False).disabled


def test_remove_records_estimate_for_unposted_cost(setup):
    """移除时余额还没反映扣款（留着的 VM 刚释放）：按运行时长 × 费率记估值，不是 0，之后也不再补结算。"""
    pool, cli, now = setup
    other = pool.register("o@example.invalid")
    cli.balances[other] = 50
    with pool.start("T4", task_id="a", estimated_minutes=10) as run:
        now[0] += 600
        assert run.keep_idle(10)
    now[0] += 60
    pool.remove(other)
    with pool.db() as db:
        row = db.execute("SELECT actual_units, late_checked, started, stopped FROM usage WHERE name=?",
                         (run.name,)).fetchone()
    assert row["late_checked"] == 1
    assert row["actual_units"] == pytest.approx(RATES["T4"] * (row["stopped"] - row["started"]) / 3600)
    assert row["actual_units"] == pytest.approx(RATES["T4"] * 660 / 3600)
    assert pool.month_used() == pytest.approx(row["actual_units"])


def test_remove_forget_failure_keeps_retryable_state(setup):
    """删凭据失败：账号停用了但没标移除，配置目录还在，可以再删一次。"""
    pool, cli, _ = setup
    other = pool.register("o@example.invalid")
    home = pool.root / "colab" / other
    home.mkdir(parents=True)
    cli.forget_fails = True
    with pytest.raises(CliError):
        pool.remove(other)
    assert pool.account(other, refresh=False).disabled and home.exists()
    cli.forget_fails = False
    pool.remove(other)
    assert other not in [a.id for a in pool.accounts(include_disabled=True)] and not home.exists()


def test_remove_and_allocation_share_account_lock(setup):
    """删凭据时拿着账号锁（开卡登记也要这把锁）；开卡那边等锁、查余额期间账号被停用（移除的第一步）就不登记、不开卡。"""
    pool, cli, _ = setup
    other = pool.register("o@example.invalid")
    cli.balances[other] = 50
    held = []
    cli.on_forget = lambda account: held.append(pool.lock(account, wait=False).__enter__() is None)
    pool.remove(other)
    assert held == [True]
    third = pool.register("t@example.invalid")
    cli.balances[third] = 50
    usage = pool._usage

    def usage_then_removed(account):
        info = usage(account)
        if account == third:
            with pool.db() as db:
                db.execute("UPDATE accounts SET enabled=0 WHERE id=?", (third,))
        return info
    pool._usage = usage_then_removed
    with pool.start("T4", task_id="b", estimated_minutes=10) as run:
        assert run.account_id == "default"
    assert not [c for c in cli.calls if c[1] == "new" and c[0] == third]


def test_remove_default_only_disables_and_busy_refused(setup):
    pool, cli, _ = setup
    with pool.start("T4", task_id="busy", estimated_minutes=10):
        with pytest.raises(ValueError):
            pool.remove("default")                                   # VM 还在跑任务
        assert not pool.account("default", refresh=False).disabled
    pool.remove("default")
    assert pool.account("default", refresh=False).disabled          # 只停用：不删本机 CLI 的登录
    assert not [c for c in cli.calls if c[1] == "forget"]
    pool.enable("default")
    assert not pool.account("default", refresh=False).disabled


def test_adopt_needs_estimated_time_before_hard_limit(setup, monkeypatch):
    """设上限 30 分钟、预计 28 分钟：只剩 25 分钟的 VM 不接手（按预计时长判，不按时限的一半）；正式接手时再核一次。"""
    pool, cli, now = setup
    with pool.start("T4", 30, task_id="first") as run:
        run.keep_idle(60)
    with pool.db() as db:
        db.execute("UPDATE usage SET started=? WHERE name=?", (now[0] - (86400 - 25 * 60), run.name))
    with pool.start("T4", 30, task_id="short", estimated_minutes=28) as fresh:
        assert not fresh.reused
    with pool.db() as db:
        db.execute("UPDATE usage SET started=? WHERE name=?", (now[0] - (86400 - 29 * 60), run.name))
    usage = pool._usage

    def slow_usage(account):                                         # 查余额那会儿过去了 2 分钟：剩 27 分钟，不够
        now[0] += 120
        return usage(account)
    monkeypatch.setattr(pool, "_usage", slow_usage)
    assert pool.adopt("T4", task_id="late", estimated_minutes=28, max_minutes=30) is None
    monkeypatch.undo()
    with pool.db() as db:
        db.execute("UPDATE usage SET started=? WHERE name=?", (now[0] - (86400 - 29 * 60), run.name))
    again = pool.adopt("T4", task_id="ok", estimated_minutes=28, max_minutes=30)
    assert again.reused and again.name == run.name
    again.stop()


def test_shutdown_stops_login_probes_and_releases_inflight(login_pool):
    """登录后的试卡还在开卡时账号池收尾：不再试下一张卡，正在开的那台进入释放后才收最后一轮。"""
    import asyncio
    import threading
    pool, cli = login_pool
    opening, release = threading.Event(), threading.Event()
    call = cli.call

    def slow_new(account, action, *args, **kw):
        if action == "new":
            opening.set()
            release.wait(5)
        return call(account, action, *args, **kw)
    cli.call = slow_new

    async def main():
        async with pool.lifespan(interval=3600):
            login = await asyncio.to_thread(pool.begin_login)
            pool.submit_code(login.id, "good")
            assert await asyncio.to_thread(opening.wait, 5)
            threading.Timer(0.3, release.set).start()
        return login
    login = asyncio.run(main())
    assert not cli.vms                                                # 正在开的那台已经释放
    login.thread.join(5)
    assert sum(c[1] == "new" for c in cli.calls) == 1 and not cli.vms  # 收尾后没再开下一张


def test_remove_new_account_while_probing(login_pool):
    """Studio 登录新加的账号刚 done、还在后台试卡时移除（登错了马上「换一个」「取消」）：试卡的 VM 不算在跑任务，
    不再试下一张，等正在开的那台释放了再删凭据。"""
    import threading
    pool, cli = login_pool
    opening, release = threading.Event(), threading.Event()
    call = cli.call

    def slow_new(account, action, *args, **kw):
        if action == "new":
            opening.set()
            release.wait(5)
        return call(account, action, *args, **kw)
    cli.call = slow_new
    login = pool.begin_login()
    pool.submit_code(login.id, "good")
    assert opening.wait(5)                                            # 第一张卡正在开
    account = digest(cli.email)
    assert pool.login_status(login.id).state == "done"
    threading.Timer(0.3, release.set).start()
    pool.remove(account)
    login.thread.join(5)
    assert sum(c[1] == "new" for c in cli.calls) == 1 and not cli.vms  # 没再试下一张；开出来的那台释放了才删凭据
    assert [c[0] for c in cli.calls if c[1] in ("release", "forget")] == [account, account]
    assert [c[1] for c in cli.calls if c[1] in ("release", "forget")] == ["release", "forget"]
    assert account not in [a.id for a in pool.accounts(include_disabled=True)] and not pool.probing
