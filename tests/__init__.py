"""Helpers and base classes for the tests."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import pytest

# -P: not what is in the current directory.
VENVCAGE_CMD = [sys.executable, "-P", "-m", "venvcage"]
# The venv's interpreter, where a path is enough.
REAL_PYTHON = "/usr/bin/python3"


def read(path):
    with open(path) as f:
        return f.read()


def write(path, text):
    with open(path, "w") as f:
        f.write(text)


def parse_rows(stdout):
    rows = [line.split("  ", 1) for line in stdout.splitlines()]
    return [[key, status.strip()] for key, status in rows]


def can_sandbox():
    if shutil.which("bwrap") is None:
        return False
    cmd = ["bwrap", "--ro-bind", "/", "/"]
    cmd += ["--unshare-user", "--unshare-pid", "true"]
    ret = subprocess.run(cmd, capture_output=True, check=False)
    return ret.returncode == 0


class VenvcageTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.env = dict(os.environ)

    def cmd(self, *args, cwd=None):
        return subprocess.run(
            [*VENVCAGE_CMD, *args],
            env=self.env,
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_refused(self, ret, msg):
        assert ret.returncode == 1
        assert ret.stdout == ""
        assert msg in ret.stderr

    def assert_read_only(self, ret):
        assert "Read-only file system" in ret.stderr


@pytest.mark.skipif(not can_sandbox(), reason="bwrap can't run here")
class CagedVenvTestCase(VenvcageTestCase):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        self.project = os.path.join(self.home, "my proj")
        os.makedirs(os.path.join(self.home, ".config"))
        os.makedirs(self.project)
        write(os.path.join(self.home, "secret"), "x")
        self.venv = os.path.join(self.project, ".venv")
        share = os.path.join(self.home, ".local", "share", "venvcage")
        self.base = share + self.project + "/base"
        # Not sys.executable: it may be a venv the sandbox can't see.
        base = os.path.realpath(sys.executable)
        subprocess.run(
            [base, "-m", "venv", "--without-pip", self.venv], check=True
        )
        self.python = os.path.join(self.venv, "bin", "python")
        self.stdlib_layout = os.path.join(self.tmp, "stdlib-bin")
        shutil.copytree(
            os.path.join(self.venv, "bin"), self.stdlib_layout, symlinks=True
        )
        # Same layout as a venv made by uv.
        self.real = os.path.realpath(self.python)
        for name in os.listdir(os.path.join(self.venv, "bin")):
            if "thon" in name:
                os.unlink(os.path.join(self.venv, "bin", name))
        os.symlink(self.real, self.python)
        os.symlink("python", self.python + "3")
        self.config = os.path.join(self.home, ".config", "venvcage.conf")
        self.env["HOME"] = self.home
        self.env.pop("XDG_CONFIG_HOME", None)
        self.env.pop("PYTHONPYCACHEPREFIX", None)
        # With a venv activated, uv run would use that one.
        self.env.pop("VIRTUAL_ENV", None)

    def write_config(self, text):
        # The interpreter running the tests may live outside /usr.
        prefix = sys.base_prefix
        ro = [prefix, os.path.realpath(prefix)]
        defaults = f"[defaults]\nro = {ro[0]}\n     {ro[1]}\n"
        write(self.config, defaults + text)

    def write_uv_cfg(self, real):
        cfg = os.path.join(self.venv, "pyvenv.cfg")
        version = ".".join(str(x) for x in sys.version_info[:3])
        home = os.path.dirname(real)
        write(cfg, f"home = {home}\nversion_info = {version}\n")

    def install(self):
        return self.cmd("install", self.project)

    def cage(self, extra=""):
        self.write_config(f"[{self.project}]\n{extra}")
        assert self.install().returncode == 0

    def py(self, code, exe=None, cwd=None):
        return subprocess.run(
            [exe or self.python, "-c", code],
            env=self.env,
            cwd=cwd or self.project,
            capture_output=True,
            text=True,
            check=False,
        )
