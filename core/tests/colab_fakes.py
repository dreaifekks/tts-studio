"""Shared in-memory fakes for Colab CLI, pool login, and account tests."""
import shutil
import sys
from pathlib import Path

import pytest

from ttsapi.compute.colab import ColabPool, RunState, WaitingForGPU, limits
from ttsapi.compute.colab.pool import RATES
from ttsapi.compute.colab import run as run_module
from ttsapi.compute.colab.cli import AllocationRefused, AllocationUnavailable, CliError


class FakeCLI:
    def __init__(self):
        self.balances = {"default": 10}
        self.vms = {}
        self.refuse = set()
        self.calls = []
        self.no_download = False
        self.ps_fails = False
        self.exec_fails = False
        self.corrupt = False
        self.forget_fails = False
        self.on_forget = None

    def api(self, account, action, *args):
        if action == "identity":
            return "default-test-digest"
        if action == "usage":
            return {
                "balance": self.balances[account],
                "gpus": ["T4", "L4", "A100", "G4", "H100"],
            }
        if action == "ps":
            if self.ps_fails:
                raise CliError("ps")
            return list(self.vms.values())
        if action == "recover":
            return self.vms.get(args[0])
        raise AssertionError(action)

    def endpoint(self, account, name):
        return self.vms.get(name)

    def call(self, account, action, *args, **kwargs):
        self.calls.append((account, action, args, kwargs))
        if action in ("new", "run"):
            if account in self.refuse:
                raise AllocationRefused()
            self.vms[args[1]] = "endpoint-" + args[1]
        elif action == "release":
            assert self.vms.pop(args[0]) == args[1]
        elif action == "forget":
            assert account != "default"
            if self.forget_fails:
                raise CliError("forget")
            if self.on_forget:
                self.on_forget(account)
        elif action in ("upload", "download"):
            src, dst = args[-2:]
            if action == "download" and (self.no_download or not Path(src).exists()):
                raise CliError("download")
            shutil.copyfile(src, dst)
            if action == "upload" and self.corrupt:
                Path(dst).write_bytes(b"oops")
        else:
            raise AssertionError(action)

    def execute(self, account, name, code, timeout):
        self.calls.append((account, "exec", code, timeout))
        if self.exec_fails:
            raise CliError("exec")
        exec(code, {})





# ---------------------------------------------------------------- 后台登录（假 CLI 子进程，不连 Google）

FAKE_LOGIN = r'''
import hashlib, json, os, pathlib, sys
sys.stderr.write("\nTo authorize colab-cli, visit this URL in any browser:\n\n  https://accounts.google.com/o/oauth2/auth?fake=1\n\n")
sys.stderr.flush()
code = sys.stdin.readline().strip()
if code != "good":
    sys.stderr.write("oauthlib.oauth2.rfc6749.errors.InvalidGrantError: (invalid_grant) Bad Request\n")
    sys.exit(1)
email = os.environ["FAKE_EMAIL"]
print("Authentication successful.", flush=True)  # CLI 自己往 stdout 打的行：主控跳过
print(json.dumps({"email": email, "account": hashlib.sha256(email.casefold().encode()).hexdigest()}), flush=True)
if sys.stdin.readline().strip() == "commit":
    pathlib.Path(os.environ["FAKE_SAVED"]).write_text(email)
    sys.exit(0)
sys.exit(1)
'''


class LoginCLI(FakeCLI):
    """login_process 起一个假的 CLI 登录子进程：stderr 打授权链接，stdin 读授权码，stdout 回邮箱，commit 后「保存凭据」。"""

    def __init__(self, tmp_path, email="new@example.invalid"):
        super().__init__()
        self.script, self.saved, self.email, self.slots = tmp_path / "fake_login.py", tmp_path / "saved", email, []
        self.script.write_text(FAKE_LOGIN)

    def login_process(self, slot):
        import os
        import subprocess
        import sys
        self.slots.append(slot)
        return subprocess.Popen([sys.executable, str(self.script)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, bufsize=1,
                                env=dict(os.environ, FAKE_EMAIL=self.email, FAKE_SAVED=str(self.saved)))


def digest(email):
    import hashlib
    return hashlib.sha256(email.casefold().encode()).hexdigest()


def finish(fn):
    fn()
