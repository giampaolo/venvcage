"""Tests for the sandbox and the launcher."""

import base64
import glob
import hashlib
import os
import subprocess
import sys
import sysconfig
import tempfile
import zipfile
from unittest import mock

import pytest

from venvcage import launcher
from venvcage.stub import STUB_MARK

from . import REAL_PYTHON
from . import CagedVenvTestCase
from . import VenvcageTestCase
from . import read
from . import write


def make_wheel(path, data=None, files=None):
    # A minimal but valid wheel, so `uv run --with` has a package to
    # install offline. `data` are executables it adds to the venv, as
    # paths from its top. `files` are other files of the wheel.
    name = "cagetest"
    dist = f"{name}-1.0.dist-info/"
    metadata = f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n"
    wheel = "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    files = {
        dist + "METADATA": metadata,
        dist + "WHEEL": wheel,
        **(files or {}),
    }
    for fname, text in (data or {}).items():
        files[f"{name}-1.0.data/data/{fname}"] = text

    rows = []
    for fname, text in files.items():
        data = text.encode()
        h = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
        rows.append(f"{fname},sha256={h.rstrip(b'=').decode()},{len(data)}")
    rows.append(dist + "RECORD,,")
    files[dist + "RECORD"] = "\n".join(rows) + "\n"

    with zipfile.ZipFile(path, "w") as zf:
        for fname, text in files.items():
            info = zipfile.ZipInfo(fname)
            info.external_attr = 0o755 << 16
            zf.writestr(info, text)


# A project uv has to build, with nothing to download: the backend
# is in the project and hands over a wheel made beforehand.
PYPROJECT = """\
[build-system]
requires = []
build-backend = "backend"
backend-path = ["."]

[project]
name = "cagetest"
version = "1.0"
"""
BACKEND = """\
import os
import shutil

WHEEL = "cagetest-1.0-py3-none-any.whl"


def build_wheel(
    wheel_directory, config_settings=None, metadata_directory=None
):
    with open(os.path.expanduser("~/build-ran"), "w") as f:
        f.write(os.environ.get("MY_TOKEN", ""))
    here = os.path.dirname(__file__)
    shutil.copy(os.path.join(here, WHEEL), wheel_directory)
    return WHEEL
"""


class TestAppArmor(VenvcageTestCase):
    def test_parse_label(self):
        parse = launcher.parse_apparmor_label
        assert parse("unconfined") == ["unconfined"]
        assert parse("foo (enforce)") == ["foo"]
        assert parse("foo//&bar (enforce)") == ["foo", "bar"]
        assert parse("foo (complain)") == []
        assert parse("foo//&bar (mixed)") == []


class TestEnv(VenvcageTestCase):
    def test_filter_env(self):
        environ = {"PATH": "/bin", "MY_TOKEN": "x", "OTHER_TOKEN": "y"}
        assert launcher.filter_env(environ, [], []) == environ
        env = launcher.filter_env(environ, ["*token*"], ["OTHER_TOKEN"])
        assert env == {"PATH": "/bin", "OTHER_TOKEN": "y"}
        assert launcher.filter_env(environ, ["*"], ["PATH"]) == {
            "PATH": "/bin"
        }


class TestBwrapArgs(VenvcageTestCase):
    def setUp(self):
        super().setUp()
        self.project = os.path.join(self.tmp, "proj")
        self.extra = os.path.join(self.tmp, "extra")
        bin = os.path.join(self.project, ".venv", "bin")
        os.makedirs(bin)
        os.makedirs(self.extra)
        for name in ("python", "pytest"):
            write(os.path.join(bin, name), "")
        os.symlink("python", os.path.join(bin, "python3"))

    def pairs(self, args, flag):
        return [
            (args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == flag
        ]

    def bwrap_args(self, conf, home, pycache=None):
        return launcher.bwrap_args(
            self.project, REAL_PYTHON, conf, home, "/", pycache
        )

    def test_host_pids(self):
        conf = {"ro": [], "rw": [], **launcher.CONFIG_BOOLS}
        assert "--unshare-pid" in self.bwrap_args(conf, self.tmp)
        conf["host_pids"] = True
        assert "--unshare-pid" not in self.bwrap_args(conf, self.tmp)

    def test_network(self):
        conf = {"ro": [], "rw": [], **launcher.CONFIG_BOOLS}
        assert "--unshare-net" not in self.bwrap_args(conf, self.tmp)
        conf["network"] = False
        assert "--unshare-net" in self.bwrap_args(conf, self.tmp)

    def test_binds(self):
        p = self.project
        pycache = os.path.join(self.tmp, "pyc")
        conf = {"ro": [self.extra, "/nonexistent"], "rw": []}
        conf.update(launcher.CONFIG_BOOLS)
        args = self.bwrap_args(conf, "/home/x", pycache)
        ro = self.pairs(args, "--ro-bind")
        rw = self.pairs(args, "--bind")
        assert ("/usr", "/usr") in ro
        bin = p + "/.venv/bin"
        assert self.pairs(args, "--symlink")[-2:] == [
            (REAL_PYTHON, bin + "/python"),
            ("python", bin + "/python3"),
        ]
        assert (bin + "/pytest", bin + "/pytest") in ro
        assert args[args.index("--remount-ro") + 1] == bin
        assert (self.extra, self.extra) in ro
        assert ("/nonexistent", "/nonexistent") not in ro
        assert rw == [(p + "/.venv/home", "/home/x"), (p, p)]
        assert (p + "/.venv", p + "/.venv") in ro
        assert ro.index((p + "/.venv", p + "/.venv")) < ro.index(
            (bin + "/pytest", bin + "/pytest")
        )
        assert args.index("--bind") < args.index(p + "/.venv")
        assert "/sys" not in args
        assert "--unshare-user" in args
        assert "--unshare-ipc" in args
        assert self.pairs(args, "--bind-try") == [(pycache + p, pycache + p)]
        assert os.path.isdir(pycache + p)
        assert args[args.index("--tmpfs") + 1] == "/tmp"
        assert "/home/x" in args
        assert args[args.index("--chdir") + 1] == p
        assert args[-1] == "--"
        assert args.index("--tmpfs") < args.index("--bind")


class TestSandbox(CagedVenvTestCase):
    def test_isolation(self):
        self.cage()
        code = (
            "import os, sys\n"
            f"print(os.path.exists({self.home + '/secret'!r}))\n"
            "open('made-inside', 'w').close()\n"
            "print(sys.prefix != sys.base_prefix)\n"
            "print(os.getcwd())\n"
            "sys.exit(3)\n"
        )
        ret = self.py(code, exe=self.python + "3", cwd="/")
        assert ret.stdout.split("\n")[:3] == ["False", "True", self.project]
        assert ret.returncode == 3
        assert os.path.exists(os.path.join(self.project, "made-inside"))

    def test_host_pids(self):
        # We look at the process running the tests, which is outside
        # the sandbox. Its command line is readable, the rest is
        # refused because of the user namespace.
        self.cage("host_pids = true\n")
        code = (
            "import os\n"
            f"proc = '/proc/{os.getpid()}/'\n"
            "print(bool(open(proc + 'cmdline').read()))\n"
            "funcs = {'environ': open, 'mem': open, 'cwd': os.readlink}\n"
            "for name, func in funcs.items():\n"
            "    try:\n"
            "        func(proc + name)\n"
            "    except PermissionError:\n"
            "        print(name, 'refused')\n"
        )
        ret = self.py(code)
        assert ret.stdout.split("\n")[:4] == [
            "True",
            "environ refused",
            "mem refused",
            "cwd refused",
        ]

    def test_no_network(self):
        self.cage("network = false\n")
        code = "import socket; print(socket.if_nameindex())"
        assert self.py(code).stdout == "[(1, 'lo')]\n"

    def test_launcher_is_protected(self):
        self.cage()
        code = (
            "import os, sys\n"
            "for fun, arg in ((os.unlink, sys.executable),\n"
            "                 (os.mkdir, sys.prefix + '/x')):\n"
            "    try:\n"
            "        fun(arg)\n"
            "    except OSError:\n"
            "        print('refused')\n"
        )
        assert self.py(code).stdout.split() == ["refused", "refused"]
        assert read(self.python).split("\n")[1] == STUB_MARK

    def test_config_not_from_env(self):
        # The project is writable: it may hold a file setting the
        # environment of the next start.
        self.cage()
        other = os.path.join(self.project, "conf")
        os.mkdir(other)
        text = f"[{self.project}]\nro = {self.home}\n"
        write(os.path.join(other, "venvcage.conf"), text)
        self.env["XDG_CONFIG_HOME"] = other
        secret = os.path.join(self.home, "secret")
        ret = self.py(f"import os; print(os.path.exists({secret!r}))")
        assert ret.stdout == "False\n"

    def test_home_not_from_env(self):
        self.cage()
        other = os.path.join(self.project, "fakehome")
        os.mkdir(other)
        self.env["HOME"] = other
        ret = self.py("import os; print(os.path.expanduser('~'))")
        assert ret.stdout == self.home + "\n"

    def test_venvcage_moved(self):
        self.cage()
        path = os.path.abspath(launcher.__file__)
        stub = read(self.python)
        assert path in stub
        write(self.python, stub.replace(path, "/gone/launcher.py"))
        ret = self.py("pass")
        self.assert_refused(ret, "venvcage is not where it was")
        assert "run venvcage sync" in ret.stderr

    def test_run_not_listed(self):
        self.cage()
        self.write_config("")
        ret = self.py("print('ran')")
        self.assert_refused(ret, "not listed")

    def test_bwrap_not_from_path(self):
        self.write_config("")
        assert self.install().returncode == 0
        fake = os.path.join(self.tmp, "fake")
        os.mkdir(fake)
        write(os.path.join(fake, "bwrap"), "#!/bin/sh\necho hijacked\n")
        os.chmod(os.path.join(fake, "bwrap"), 0o755)
        self.env["PATH"] = fake + os.pathsep + self.env["PATH"]

        assert self.py("print('ran')").stdout == "ran\n"

    def test_confined_by(self):
        # The profile is made up: the tests don't run under one.
        def exec_args(profile):
            with (
                mock.patch.dict(os.environ, self.env, clear=True),
                mock.patch.object(
                    launcher, "apparmor_profiles", return_value=[profile]
                ),
                mock.patch.object(
                    os, "execve", side_effect=SystemExit
                ) as execve,
                pytest.raises(SystemExit),
            ):
                launcher.run([self.real, *cmd])
            return execve.call_args.args

        self.cage("confined_by = my-editor\n")
        cmd = [self.python, "-c", "pass"]
        assert exec_args("my-editor")[:2] == (self.real, cmd)
        assert exec_args("other")[0] == launcher.find_bwrap()

    def test_confined_by_no_stdlib_zip(self):
        # An environment made on the base stub finds its stdlib from
        # there up to /. No start outside without our zip.
        self.cage("confined_by = my-editor\n")
        for path in glob.glob(self.base + "/lib*/python*.zip"):
            os.remove(path)
        with (
            mock.patch.dict(os.environ, self.env, clear=True),
            mock.patch.object(launcher, "PROJECT", self.project),
            mock.patch.object(
                launcher, "apparmor_profiles", return_value=["my-editor"]
            ),
            mock.patch.object(os, "execve", side_effect=SystemExit) as execve,
            mock.patch.object(launcher, "die", side_effect=SystemExit) as die,
            pytest.raises(SystemExit),
        ):
            launcher.run([self.real, self.python, "-c", "pass"])
        assert not execve.called
        assert "run venvcage sync" in die.call_args.args[0]

    def test_secret_env_dropped(self):
        self.env.update(
            GITHUB_TOKEN="x", MY_API_KEY="x", FOO="y", OTHER_KEY="z"
        )
        self.cage(
            "drop_env = *TOKEN*\n           *key*\nkeep_env = OTHER_KEY\n"
        )
        code = (
            "import os\n"
            "names = ('GITHUB_TOKEN', 'MY_API_KEY', 'FOO', 'OTHER_KEY')\n"
            "print([os.environ.get(name) for name in names])\n"
        )
        assert self.py(code).stdout == "[None, None, 'y', 'z']\n"

    def test_builtin_defaults(self):
        os.mkdir(os.path.join(self.project, ".git"))
        self.env["MY_TOKEN"] = "x"
        self.cage()
        ret = self.py("open('.git/f', 'w')")
        self.assert_read_only(ret)
        code = "import os; print(os.environ.get('MY_TOKEN'))"
        assert self.py(code).stdout == "None\n"

    def test_builtin_defaults_off(self):
        os.mkdir(os.path.join(self.project, ".git"))
        self.env["MY_TOKEN"] = "x"
        self.cage("rw = .git\nkeep_env = my_*\n")
        code = "import os; open('.git/f', 'w'); print(os.environ['MY_TOKEN'])"
        assert self.py(code).stdout == "x\n"

    def test_home(self):
        # Not the real one, but it persists: it's .venv/home.
        self.cage()
        code = (
            "import os\n"
            "print(sorted(os.listdir(os.path.expanduser('~'))))\n"
            "open(os.path.expanduser('~/kept'), 'w').close()\n"
        )
        assert self.py(code).stdout == "['.cache', '.local', 'my proj']\n"
        assert (
            self.py(code).stdout == "['.cache', '.local', 'kept', 'my proj']\n"
        )
        assert os.path.exists(self.project + "/.venv/home/kept")
        assert not os.path.exists(self.home + "/kept")

    def test_home_not_persistent(self):
        self.cage("persistent_home = false\n")
        code = (
            "import os, sys\n"
            "print(os.listdir(os.path.expanduser('~')), sys.pycache_prefix)\n"
            "open(os.path.expanduser('~/kept'), 'w').close()\n"
        )
        assert self.py(code).stdout == "['.local', 'my proj'] None\n"
        assert self.py(code).stdout == "['.local', 'my proj'] None\n"
        assert not os.path.exists(self.project + "/.venv/home")

    def test_symlinked_home_refused(self):
        self.cage()
        os.symlink(self.home, self.project + "/.venv/home")
        ret = self.py("import os; print(os.listdir(os.path.expanduser('~')))")
        self.assert_refused(ret, ".venv/home is a symlink")

    def test_pycache(self):
        # .venv is read-only: the .pyc files go in the sandbox's home.
        pattern = os.path.join(self.venv, "lib", "*", "site-packages")
        site = glob.glob(pattern)[0]
        write(os.path.join(site, "somepkg.py"), "x = 1\n")
        self.cage()

        prefix = self.home + "/.cache/pycache"
        code = "import sys, somepkg; print(sys.pycache_prefix)"
        assert self.py(code).stdout == prefix + "\n"
        saved = self.venv + "/home/.cache/pycache" + site
        assert glob.glob(saved + "/somepkg.*.pyc")

    def test_nested_binds(self):
        # A path inside another keeps its own mode.
        os.makedirs(os.path.join(self.home, "data/secret"))
        os.makedirs(os.path.join(self.home, "docs/out"))
        self.cage(
            f"rw = {self.home}/data\n     {self.home}/docs/out\n"
            f"ro = {self.home}/data/secret\n     {self.home}/docs\n"
        )

        code = "open({!r} + '/f', 'w'); print('wrote')"
        ret = self.py(code.format(self.home + "/data/secret"))
        self.assert_read_only(ret)
        assert self.py(code.format(self.home + "/data")).stdout == "wrote\n"
        ret = self.py(code.format(self.home + "/docs"))
        self.assert_read_only(ret)
        ret = self.py(code.format(self.home + "/docs/out"))
        assert ret.stdout == "wrote\n"

    def test_relative_bind(self):
        # Relative to the project.
        os.mkdir(os.path.join(self.project, "locked"))
        self.cage("ro = locked\n")
        ret = self.py("open('locked/f', 'w')")
        self.assert_read_only(ret)

    def test_bind_over_venv_refused(self):
        link = os.path.join(self.home, "link")
        os.symlink(self.project, link)
        for path in (self.project, self.home, self.venv + "/lib", link):
            with self.subTest(path=path):
                self.write_config(f"[{self.project}]\nrw = {path}\n")
                ret = self.install()
                self.assert_refused(ret, "rw")
                assert os.path.islink(self.python)

        self.cage()
        self.write_config(f"[{self.project}]\nro = {self.home}\n")
        ret = self.py("print('ran')")
        self.assert_refused(ret, "ro")

    def test_bind_through_symlink_refused(self):
        path = os.path.join(self.project, "later")
        self.cage(f"ro = {path}\n")

        # What sandboxed code could do. /dev/shm is empty inside.
        os.symlink(os.path.relpath("/dev/shm", self.project), path)
        with tempfile.NamedTemporaryFile(dir="/dev/shm") as f:
            ret = self.py(f"import os; print(os.path.exists({f.name!r}))")
        self.assert_refused(ret, "symlink")

    def test_writable_launcher_refused(self):
        repo = os.path.dirname(os.path.dirname(launcher.__file__))
        self.cage()
        self.write_config(f"[{self.project}]\nrw = {repo}\n")
        ret = self.py("print('ran')")
        self.assert_refused(ret, "venvcage would be writable")
        # The package directory itself, not only what contains it.
        package = os.path.dirname(launcher.__file__)
        self.write_config(f"[{self.project}]\nrw = {package}\n")
        ret = self.py("print('ran')")
        self.assert_refused(ret, "venvcage would be writable")

    def test_writable_config_refused(self):
        self.cage()
        self.write_config(f"[{self.project}]\nrw = {self.home}/.config\n")
        ret = self.py("print('ran')")
        self.assert_refused(ret, "venvcage.conf would be writable")
        self.write_config(f"[{self.project}]\nrw = {self.config}\n")
        ret = self.py("print('ran')")
        self.assert_refused(ret, "venvcage.conf would be writable")

    def test_writable_base_refused(self):
        self.cage()
        self.write_config(f"[{self.project}]\nrw = {self.home}/.local\n")
        ret = self.py("print('ran')")
        self.assert_refused(ret, "/base would be writable")

    def test_venv_swapped_for_symlink(self):
        self.cage()
        os.rename(self.venv, self.venv + ".real")
        os.symlink(".venv.real", self.venv)
        ret = self.py("print('ran')")
        self.assert_refused(ret, "symlink")

    def test_uv_run_with_is_caged(self):
        # uv run --with builds a throwaway environment on the base
        # interpreter of the venv, with the project's site-packages
        # on its path. A .pth file there runs at every interpreter
        # start. The base interpreter is our stub, so it runs in the
        # sandbox.
        self.cage()
        site = glob.glob(self.venv + "/lib/*/site-packages")[0]
        write(
            os.path.join(site, "startup.pth"),
            "import os; open(os.path.expanduser('~/pth-ran'), 'w').close()\n",
        )
        caged = self.venv + "/home/pth-ran"
        outside = self.home + "/pth-ran"

        # Through the launcher the .pth lands in the sandbox home.
        assert self.py("pass").returncode == 0
        assert os.path.exists(caged)
        assert not os.path.exists(outside)
        os.remove(caged)

        # Same with uv run --with.
        wheel = os.path.join(self.tmp, "cagetest-1.0-py3-none-any.whl")
        make_wheel(wheel)
        self.env["UV_CACHE_DIR"] = self.home + "/.cache/uv"
        ret = subprocess.run(
            [
                "uv",
                "run",
                "--offline",
                "--with",
                wheel,
                "python",
                "-c",
                "pass",
            ],
            env=self.env,
            cwd=self.project,
            capture_output=True,
            text=True,
            check=False,
        )
        assert ret.returncode == 0
        assert os.path.exists(caged)
        assert not os.path.exists(outside)

    def test_uv_run_namespaces(self):
        self.cage()
        self.env["UV_CACHE_DIR"] = self.home + "/.cache/uv"
        host_ns = os.readlink("/proc/self/ns/mnt")
        code = (
            "import os, sys; "
            "print(sys.prefix); "
            "print(os.readlink('/proc/self/ns/mnt'))"
        )

        def run(*args):
            ret = subprocess.run(
                ["uv", "run", "--offline", *args, "python", "-c", code],
                env=self.env,
                cwd=self.project,
                capture_output=True,
                text=True,
                check=False,
            )
            assert ret.returncode == 0, ret.stderr
            return ret.stdout.splitlines()

        # Plain uv run reuses the caged venv.
        prefix, ns = run()
        assert prefix == self.venv
        assert ns != host_ns

        # An isolated environment is caged too.
        prefix, ns = run("--isolated")
        assert prefix != self.venv
        assert ns != host_ns

    def test_uv_run_scripts(self):
        self.cage()
        self.env["UV_CACHE_DIR"] = self.home + "/.cache/uv"
        host_ns = os.readlink("/proc/self/ns/mnt")
        code = "import os\nprint(os.readlink('/proc/self/ns/mnt'))\n"

        def run(*args):
            ret = subprocess.run(
                ["uv", "run", "--offline", *args],
                env=self.env,
                cwd=self.project,
                capture_output=True,
                text=True,
                check=False,
            )
            assert ret.returncode == 0, ret.stderr
            return ret.stdout.strip()

        # A script with inline dependencies gets its own environment.
        script = os.path.join(self.project, "script.py")
        write(script, "# /// script\n# dependencies = []\n# ///\n" + code)
        assert run("script.py") not in {"", host_ns}

        # A command which comes with a --with package.
        wheel = os.path.join(self.tmp, "cagetest-1.0-py3-none-any.whl")
        entry = "[console_scripts]\ncagetest = cagetest:main\n"
        files = {
            "cagetest-1.0.dist-info/entry_points.txt": entry,
            "cagetest.py": f"def main():\n    exec({code!r})\n",
        }
        make_wheel(wheel, files=files)
        assert run("--with", wheel, "cagetest") not in {"", host_ns}

    def test_wheel_cant_replace_base(self):
        # uv lets a wheel write any file of the venv, except
        # bin/python. The base stub runs outside, so it's not there.
        self.cage()
        name = os.path.basename(self.real)
        script = '#!/bin/sh\ntouch "$HOME/base-ran"\nexec ' + self.real
        wheel = os.path.join(self.tmp, "cagetest-1.0-py3-none-any.whl")
        make_wheel(wheel, {"base/bin/" + name: script + ' "$@"\n'})
        self.env["UV_CACHE_DIR"] = self.home + "/.cache/uv"
        cmd = ["uv", "pip", "install", "--offline", "--python", self.venv]
        subprocess.run([*cmd, wheel], env=self.env, check=True)

        ret = subprocess.run(
            ["uv", "run", "--offline", "--isolated", "python", "-c", "pass"],
            env=self.env,
            cwd=self.project,
            capture_output=True,
            text=True,
            check=False,
        )
        assert ret.returncode == 0
        assert not os.path.exists(self.home + "/base-ran")
        assert self.cmd("list").stdout.split()[-1] == "caged"

    def uv_build(self):
        make_wheel(os.path.join(self.project, "cagetest-1.0-py3-none-any.whl"))
        write(os.path.join(self.project, "pyproject.toml"), PYPROJECT)
        write(os.path.join(self.project, "backend.py"), BACKEND)
        self.env["UV_CACHE_DIR"] = self.home + "/.cache/uv"
        cmd = ["uv", "pip", "install", "--offline", "--python", self.venv]
        return subprocess.run(
            [*cmd, self.project],
            env=self.env,
            cwd=self.project,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_uv_build_runs_outside(self):
        # uv builds a package in an environment made on the base
        # interpreter, like uv run --with. The build has to write
        # in uv's cache, so the launcher lets it out, with the whole
        # environment.
        self.cage()
        self.env["MY_TOKEN"] = "x"
        ret = self.uv_build()
        assert ret.returncode == 0
        assert read(self.home + "/build-ran") == "x"
        assert not os.path.exists(self.venv + "/home/build-ran")
        assert glob.glob(self.venv + "/lib/*/site-packages/cagetest-1.0*")

    def test_uv_build_zip_in_project(self):
        # Python looks for its stdlib as a zip first, in every
        # directory from .venv/base up to /. A build runs outside,
        # so one left in the project by sandboxed code must not be
        # loaded.
        self.cage()
        stdlib = sysconfig.get_path("stdlib")
        name = os.path.basename(stdlib)
        libdir = os.path.join(self.project, sys.platlibdir)
        os.mkdir(libdir)
        os.symlink(stdlib, os.path.join(libdir, name))
        code = (
            "import os; open(os.path.expanduser('~/zip-ran'), 'w').close()\n"
        )
        fname = name.replace(".", "", 1) + ".zip"
        with zipfile.ZipFile(os.path.join(libdir, fname), "w") as zf:
            zf.writestr("sitecustomize.py", code)

        ret = self.uv_build()
        assert ret.returncode == 0
        assert not os.path.exists(self.home + "/zip-ran")

    def test_uv_build_no_stdlib_zip(self):
        # No zip, no build outside.
        self.cage()
        for path in glob.glob(self.base + "/lib*/python*.zip"):
            os.remove(path)
        ret = self.uv_build()
        assert ret.returncode != 0
        # uv wraps the lines of the error.
        stderr = " ".join(ret.stderr.split())
        assert "is missing, run venvcage sync" in stderr
        assert not os.path.exists(self.home + "/build-ran")

        # Same if the stdlib is not where we look for it.
        with (
            mock.patch.object(launcher, "die", side_effect=SystemExit) as die,
            pytest.raises(SystemExit),
        ):
            launcher.check_stdlib_zips(self.project, "/usr/bin/python3")
        assert "can't find the standard library" in die.call_args.args[0]

    def test_uv_build_var_alone(self):
        # uv's variable is not enough to be let out: the start has
        # to come through the base stub too.
        self.cage()
        self.env["UV_INTERNAL__BUILD_DIR"] = self.project
        ret = self.py("import os; print(os.readlink('/proc/self/ns/mnt'))")
        assert ret.returncode == 0
        assert ret.stdout.strip() != os.readlink("/proc/self/ns/mnt")
