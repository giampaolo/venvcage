"""Tests for the commands."""

import contextlib
import glob
import io
import os
import shutil
import subprocess
import sys
from importlib import metadata
from unittest import mock

import pytest

import venvcage
import venvcage.stub
from venvcage import cli
from venvcage import launcher
from venvcage.stub import STUB_MARK

from . import VENVCAGE_CMD
from . import CagedVenvTestCase
from . import VenvcageTestCase
from . import parse_rows
from . import read
from . import write


class TTY(io.StringIO):
    def isatty(self):
        return True


class TestColor(VenvcageTestCase):
    def test_color(self):
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop("NO_COLOR", None)
        red = launcher.color("x", launcher.RED, TTY())
        assert red == "\033[31mx\033[0m"
        assert launcher.color("x", launcher.RED, io.StringIO()) == "x"
        os.environ["NO_COLOR"] = "1"
        assert launcher.color("x", launcher.RED, TTY()) == "x"


class TestInstall(CagedVenvTestCase):
    def test_install_adds_project(self):
        self.write_config("")
        assert self.install().returncode == 0
        assert self.install().returncode == 0
        lines = read(self.config).split("\n")
        assert lines[-3:] == ["", "[~/my proj]", ""]
        assert lines.count("[~/my proj]") == 1
        assert self.py("print('ran')").stdout == "ran\n"

    def uv_python(self):
        # A Python downloaded by uv: visible with no config, wherever
        # the one running the tests is.
        bin = os.path.join(self.home, ".local/share/uv/python/cpython/bin")
        os.makedirs(bin)
        real = os.path.join(bin, "python3")
        shutil.copy(os.path.realpath(self.python), real)
        os.unlink(self.python)
        os.symlink(real, self.python)

    def test_install_no_config(self):
        self.uv_python()
        ret = self.install()
        assert ret.stderr == ""
        assert read(self.config) == "[~/my proj]\n"

    def test_install_blank_config(self):
        self.uv_python()
        write(self.config, "\n\n")
        assert self.install().returncode == 0
        assert read(self.config) == "[~/my proj]\n"

    def test_temp_file(self):
        self.cage()
        bin = os.path.dirname(self.python)
        assert not [x for x in os.listdir(bin) if x.startswith(".python")]

    def test_no_bwrap(self):
        self.write_config("")
        config = read(self.config)
        real = os.readlink(self.python)
        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, self.env, clear=True),
            mock.patch.object(launcher, "BWRAP", ("/nonexistent/bwrap",)),
            contextlib.redirect_stderr(err),
            pytest.raises(SystemExit),
        ):
            cli.install(self.project)
        assert "install bubblewrap" in err.getvalue()
        assert os.readlink(self.python) == real
        assert read(self.config) == config

    def test_temp_file_cleanup(self):
        # The rename fails: python is a directory here.
        python = os.path.join(self.tmp, "bin", "python")
        os.makedirs(os.path.join(python, "sub"))
        with pytest.raises(IsADirectoryError):
            venvcage.stub.write(python, "x")
        assert os.listdir(os.path.dirname(python)) == ["python"]
        assert os.listdir(python) == ["sub"]

    def test_concurrent(self):
        self.write_config(f"[{self.project}]\n")
        cmd = [*VENVCAGE_CMD, "install", self.project]
        procs = [
            subprocess.Popen(cmd, env=self.env, stderr=subprocess.PIPE)
            for _ in range(40)
        ]
        errors = [proc.communicate()[1] for proc in procs]
        assert errors == [b""] * 40
        assert [proc.returncode for proc in procs] == [0] * 40
        assert self.py("print('ran')").stdout == "ran\n"

    def test_current_project(self):
        # With no argument: the project around the current directory.
        sub = os.path.join(self.project, "src", "pkg")
        os.makedirs(sub)
        self.write_config("")
        ret = self.cmd("install", cwd=sub)
        assert ret.stdout == f"installed in {self.project}\n"
        ret = self.cmd("show", cwd=sub)
        assert ret.stdout.startswith("[~/my proj]\n")
        ret = self.cmd("uninstall", cwd=sub)
        assert ret.stdout == f"uninstalled from {self.project}\n"

        ret = self.cmd("install", cwd=self.home)
        msg = f"no .venv in {self.home} or its parents"
        self.assert_refused(ret, msg)

    def test_nearest_project(self):
        self.write_config("")
        inner = os.path.join(self.project, "inner")
        os.makedirs(os.path.join(inner, ".venv"))
        ret = self.cmd("show", cwd=inner)
        self.assert_refused(ret, f"{inner} is not listed")

        # Not a directory: refused, the outer project is not taken.
        os.rmdir(os.path.join(inner, ".venv"))
        write(os.path.join(inner, ".venv"), "")
        ret = self.cmd("install", cwd=inner)
        self.assert_refused(ret, f"no .venv in {inner}")
        assert os.path.islink(self.python)

    def test_install_dry_run(self):
        # What sync --dry-run runs for each project.
        self.uv_python()
        ret = self.cmd("install", "--dry-run", self.project)
        assert ret.stdout == f"would install in {self.project}\n"
        assert os.path.islink(self.python)
        assert not os.path.exists(self.config)
        bin = os.path.dirname(self.python)
        assert not [x for x in os.listdir(bin) if x.startswith(".python")]

    def test_install_again(self):
        self.cage()
        stub = read(self.python)
        write(
            self.python, stub.replace(launcher.__file__, "/moved/launcher.py")
        )
        assert self.py("print('ran')").returncode != 0
        assert self.install().returncode == 0
        assert read(self.python) == stub
        assert self.py("print('ran')").stdout == "ran\n"

    def test_stdlib_layout_refused(self):
        self.write_config(f"[{self.project}]\n")
        bin = os.path.dirname(self.python)
        shutil.rmtree(bin)
        shutil.copytree(self.stdlib_layout, bin, symlinks=True)
        ret = self.install()
        self.assert_refused(ret, "layout")
        assert os.path.islink(self.python)

    def test_interpreter_not_visible(self):
        write(self.config, f"[{self.project}]\n")
        os.unlink(self.python)
        os.symlink(os.path.join(self.home, "secret"), self.python)
        ret = self.install()
        self.assert_refused(ret, "visible")
        assert os.path.islink(self.python)

    def test_venv_from_caged_python(self):
        # What `uv venv --allow-existing -p .venv/bin/python` leaves.
        self.cage()
        os.unlink(self.python)
        os.symlink(glob.glob(self.base + "/bin/python*")[0], self.python)
        self.assert_refused(self.install(), "recreate the venv")

    def test_unreadable_interpreter(self):
        self.write_config(f"[{self.project}]\n")
        target = os.path.join(self.home, "python")
        write(target, "")
        os.chmod(target, 0)
        os.unlink(self.python)
        os.symlink(target, self.python)
        ret = self.install()
        self.assert_refused(ret, "can't read")
        assert "Traceback" not in ret.stderr

    def test_symlinked_venv_refused(self):
        self.write_config(f"[{self.project}]\n")
        os.rename(self.venv, self.venv + ".real")
        os.symlink(".venv.real", self.venv)
        ret = self.install()
        self.assert_refused(ret, "symlink")
        assert os.path.islink(self.python)

    def test_line_break_in_name(self):
        # The name would add a key to the section of another project.
        project = os.path.join(self.home, "a]\nhost_pids = true\n[b")
        os.rename(self.project, project)
        ret = self.cmd("install", project)
        self.assert_refused(ret, "line break")
        assert not os.path.exists(self.config)
        assert os.path.islink(os.path.join(project, ".venv", "bin", "python"))

    def test_no_venv(self):
        os.mkdir(os.path.join(self.tmp, "empty"))
        for name in ("install", "uninstall"):
            with self.subTest(name=name):
                ret = self.cmd(name, "empty", cwd=self.tmp)
                assert ret.returncode == 1
                msg = f"venvcage: no .venv in {self.tmp}/empty\n"
                assert ret.stderr == msg
        assert not os.path.exists(self.config)


class TestUninstall(CagedVenvTestCase):
    def test_uninstall(self):
        self.write_config("")
        real = os.readlink(self.python)
        ret = self.cmd("uninstall", self.project)
        self.assert_refused(ret, "not installed")

        self.cage()
        ret = self.cmd("uninstall", self.project)
        assert ret.stdout == f"uninstalled from {self.project}\n"
        assert os.readlink(self.python) == real
        assert not os.path.exists(self.home + "/.local/share/venvcage")
        code = f"import os; print(os.path.exists({self.home + '/secret'!r}))"
        assert self.py(code).stdout == "True\n"
        assert self.project not in read(self.config)

    def test_removes_home(self):
        self.cage()
        home = self.venv + "/home"
        assert self.py("print('ran')").stdout == "ran\n"
        assert os.listdir(home)
        ret = self.cmd("uninstall", self.project)
        lines = [f"uninstalled from {self.project}", f"removed {home}"]
        assert ret.stdout.splitlines() == lines
        assert not os.path.exists(home)

    def test_removes_section(self):
        self.write_config("")
        defaults = read(self.config)
        other = "# Other.\n[~/other]\nrw = /x\n"
        section = f"# Mine.\n[{self.project}]\nro = /sys\n"
        self.write_config(f"\n{section}\n{other}")
        assert self.install().returncode == 0

        ret = self.cmd("uninstall", self.project)
        assert ret.returncode == 0
        assert ret.stdout.endswith(f"removed from the config:\n{section}")
        assert read(self.config) == f"{defaults}\n{other}"

    def test_not_caged(self):
        # Listed in the config, with or without a venv.
        self.write_config(f"[{self.project}]\n[~/gone]\n")
        for project in (self.project, self.home + "/gone"):
            with self.subTest(project=project):
                assert self.cmd("uninstall", project).returncode == 0
        assert "[" not in read(self.config).replace("[defaults]", "")


class TestList(CagedVenvTestCase):
    def test_list(self):
        other = os.path.join(self.home, "other")
        os.makedirs(os.path.join(other, ".venv", "bin"))
        self.cage("[~/other]\n[~/gone]\n")
        ret = self.cmd("list")
        assert parse_rows(ret.stdout) == [
            [self.project, "caged"],
            ["~/other", "NOT caged"],
            ["~/gone", "missing"],
        ]

    def test_list_broken_stub(self):
        self.cage()
        write(self.python, f"#!/bin/sh\n{STUB_MARK}\nexec nothing\n")
        ret = self.cmd("list")
        assert ret.returncode == 0
        assert ret.stdout.split("  ", 1) == [self.project, "broken\n"]

    def test_list_venv_from_caged_python(self):
        self.cage()
        os.unlink(self.python)
        os.symlink(glob.glob(self.base + "/bin/python*")[0], self.python)
        ret = self.cmd("list")
        assert ret.stdout.split("  ", 1) == [self.project, "broken\n"]


class TestShow(CagedVenvTestCase):
    def test_show(self):
        self.write_config(f"[{self.project}]\nro = /sys\nhost_pids = true\n")
        ret = self.cmd("show", self.project)
        lines = ret.stdout.splitlines()
        assert lines[0] == "[~/my proj]"
        assert "ro = ~/.cache/uv" in lines
        assert "     ~/my proj/.git" in lines
        assert "     /sys" in lines
        assert "rw =" in lines
        assert "drop_env = *TOKEN*" in lines
        assert lines[-3:] == [
            "host_pids = true",
            "persistent_home = true",
            "network = true",
        ]

    def test_show_warnings(self):
        self.write_config(
            f"[{self.project}]\n"
            "ro = ~/.cache/uv\n     /nonexistent\n     /usr/share\n"
            "rw = /usr/share\n"
        )
        ret = self.cmd("show", self.project)
        assert ret.stdout.count("~/.cache/uv") == 1
        assert ret.stderr.splitlines() == [
            "warning: ro = ~/.cache/uv is built in, no need to list it",
            "warning: ro = /nonexistent doesn't exist, it's skipped",
            "warning: /usr/share is both ro and rw, it's read-only",
        ]


class TestCheck(CagedVenvTestCase):
    def test_check(self):
        os.makedirs(os.path.join(self.home, "other", ".venv", "bin"))
        self.cage("ro = /nonexistent\n")
        ret = self.cmd("check")
        assert ret.returncode == 0
        assert parse_rows(ret.stdout) == [[self.project, "ok"]]
        warning = f"warning: {self.project}: ro = /nonexistent doesn't exist"
        assert warning + ", it's skipped" in ret.stderr.splitlines()

    def test_check_not_caged(self):
        os.makedirs(os.path.join(self.home, "other", ".venv", "bin"))
        self.cage("[~/other]\n[~/gone]\n")
        ret = self.cmd("check")
        assert ret.returncode == 1
        assert parse_rows(ret.stdout) == [
            [self.project, "ok"],
            ["~/other", "NOT caged"],
            ["~/gone", "missing"],
        ]

    def test_check_failed(self):
        self.cage()
        os.symlink(self.home, self.project + "/.venv/home")
        ret = self.cmd("check")
        assert ret.returncode == 1
        assert ret.stdout.startswith(f"{self.project}  failed: ")
        assert ".venv/home is a symlink" in ret.stdout

    def test_check_stale(self):
        self.cage()
        write(self.python, read(self.python).replace(" -I -S ", " -S -I "))
        ret = self.cmd("check")
        assert ret.returncode == 0
        assert ret.stdout == f"{self.project}  stale, run venvcage sync\n"

    def test_check_launcher_gone(self):
        self.cage()
        stub = read(self.python)
        exe = os.path.realpath(sys.executable)
        write(
            self.python,
            stub.replace(f"exec {exe} ", "exec /gone/python3 "),
        )
        ret = self.cmd("check")
        assert ret.returncode == 1
        assert (
            ret.stdout
            == f"{self.project}  failed: the launcher's Python is gone"
            " (/gone/python3), run venvcage install again\n"
        )


class TestSync(CagedVenvTestCase):
    def test_sync(self):
        self.write_config(f"[{self.project}]\n[~/gone]\n")
        ret = self.cmd("sync")
        assert ret.returncode == 1
        gone = f"failed: no .venv in {self.home}/gone"
        rows = [[self.project, "caged"], ["~/gone", gone]]
        assert parse_rows(ret.stdout) == rows
        assert self.py("print('ran')").stdout == "ran\n"
        assert read(self.python).split("\n")[1] == STUB_MARK

        inode = os.stat(self.python).st_ino
        ret = self.cmd("sync")
        assert parse_rows(ret.stdout)[0] == [self.project, "ok"]
        assert os.stat(self.python).st_ino == inode

    def test_not_executable_launcher(self):
        self.cage()
        os.chmod(self.python, 0o644)
        ret = self.cmd("sync")
        assert parse_rows(ret.stdout) == [[self.project, "updated"]]
        assert self.py("print('ran')").stdout == "ran\n"

    def test_unreadable_launcher(self):
        if os.geteuid() == 0:
            pytest.skip("root can read any file")
        real = os.readlink(self.python)
        self.cage()
        self.write_uv_cfg(real)
        self.write_config(f"[{self.project}]\n[~/gone]\n")
        os.chmod(self.python, 0)
        ret = self.cmd("sync")
        assert ret.returncode == 1
        rows = parse_rows(ret.stdout)
        assert rows[0][1].startswith(f"failed: can't read {self.python}")
        assert rows[1][0] == "~/gone"
        assert "Traceback" not in ret.stderr

    def test_uninstalled_stays_out(self):
        self.cage()
        assert self.cmd("uninstall", self.project).returncode == 0
        ret = self.cmd("sync")
        assert ret.returncode == 0
        assert ret.stdout == ""
        assert os.path.islink(self.python)

    def test_orphaned_base_removed(self):
        self.cage()
        self.write_config("")
        assert self.cmd("sync", "--dry-run").returncode == 0
        assert os.path.isdir(self.base)
        assert self.cmd("sync").returncode == 0
        root = os.path.join(self.home, ".local/share/venvcage")
        assert not os.path.exists(root)

    def test_dry_run(self):
        self.write_config(f"[{self.project}]\n[~/gone]\n")
        ret = self.cmd("sync", "--dry-run")
        assert ret.returncode == 1
        gone = f"failed: no .venv in {self.home}/gone"
        rows = [[self.project, "would cage"], ["~/gone", gone]]
        assert parse_rows(ret.stdout) == rows
        assert os.path.islink(self.python)

        self.cage()
        ret = self.cmd("sync", "--dry-run")
        assert ret.returncode == 0
        assert parse_rows(ret.stdout) == [[self.project, "ok"]]

        os.chmod(self.python, 0o644)
        ret = self.cmd("sync", "--dry-run")
        assert ret.returncode == 1
        assert parse_rows(ret.stdout) == [[self.project, "would update"]]
        assert not os.access(self.python, os.X_OK)

    def test_cwd_not_imported(self):
        # A venvcage.py in the current directory must not be run.
        self.write_config(f"[{self.project}]\n")
        marker = os.path.join(self.tmp, "hijacked")
        fake = f"open({marker!r}, 'w').close()\n"
        write(os.path.join(self.project, "venvcage.py"), fake)
        ret = self.cmd("sync", cwd=self.project)
        assert ret.returncode == 0
        assert not os.path.exists(marker)

    def test_stale_launcher(self):
        self.cage()
        stub = read(self.python)
        exe = os.path.realpath(sys.executable)
        write(self.python, stub.replace(f"exec {exe} ", "exec /gone/py "))
        ret = self.cmd("sync")
        assert ret.returncode == 0
        assert parse_rows(ret.stdout) == [[self.project, "updated"]]
        assert read(self.python) == stub

    def test_no_base(self):
        self.cage()
        shutil.rmtree(self.base)
        ret = self.py("pass")
        self.assert_refused(ret, "is missing, run venvcage sync")

        ret = self.cmd("sync")
        assert parse_rows(ret.stdout) == [[self.project, "updated"]]
        assert self.py("print('ran')").stdout == "ran\n"

    def test_no_stdlib_zip(self):
        self.cage()
        zips = glob.glob(self.base + "/lib*/python*.zip")
        assert zips
        os.remove(zips[0])
        ret = self.cmd("list")
        assert parse_rows(ret.stdout) == [[self.project, "stale"]]

        ret = self.cmd("sync")
        assert parse_rows(ret.stdout) == [[self.project, "updated"]]
        assert os.path.isfile(zips[0])

    def test_other_format_launcher(self):
        # As written by another version of venvcage.
        real = os.readlink(self.python)
        self.cage()
        stub = read(self.python)
        broken = "\n".join(stub.split("\n")[:2]) + "\nreal=/usr/bin/foo\n"
        write(self.python, broken)
        ret = self.cmd("sync")
        assert parse_rows(ret.stdout)[0][1].startswith("failed: can't read")

        self.write_uv_cfg(real)
        ret = self.cmd("sync")
        assert parse_rows(ret.stdout) == [[self.project, "caged"]]
        assert read(self.python) == stub
        write(self.python, broken)
        ret = self.cmd("uninstall", self.project)
        assert ret.returncode == 0
        assert os.readlink(self.python) == real

    def test_other_format_bad_cfg(self):
        real = os.readlink(self.python)
        home = os.path.dirname(real)
        self.cage()
        stub = read(self.python)
        broken = "\n".join(stub.split("\n")[:2]) + "\nreal=/usr/bin/foo\n"
        write(self.python, broken)
        cases = [
            f"home = {home}\n",
            "home = /nonexistent\nversion_info = 3.14.0\n",
            "\xff\xfe = \xff\n",
        ]
        for text in cases:
            with self.subTest(text=text):
                with open(os.path.join(self.venv, "pyvenv.cfg"), "wb") as f:
                    f.write(text.encode("latin-1"))
                ret = self.cmd("sync", cwd=self.project)
                status = parse_rows(ret.stdout)[0][1]
                assert status.startswith("failed: can't read the interpreter")
                assert read(self.python) == broken

    def test_foreign_file_refused(self):
        real = os.readlink(self.python)
        self.write_config(f"[{self.project}]\n")
        self.write_uv_cfg(real)
        os.unlink(self.python)
        write(self.python, "#!/bin/sh\n")
        ret = self.cmd("sync")
        status = parse_rows(ret.stdout)[0][1]
        assert status.startswith("failed: unsupported venv layout")
        ret = self.cmd("uninstall", self.project)
        assert ret.returncode == 0
        assert read(self.python) == "#!/bin/sh\n"


class TestRun(CagedVenvTestCase):
    def test_run(self):
        self.cage()
        script = 'cat ~/secret; echo "$VIRTUAL_ENV"; python -c "print(1)"'
        ret = self.cmd("run", "sh", "-c", script, cwd=self.project)
        assert ret.stdout == f"{self.venv}\n1\n"
        assert "secret: No such file" in ret.stderr
        ret = self.cmd("run", "--project", self.project, "sh", "-c", "exit 3")
        assert ret.returncode == 3

    def test_separator(self):
        self.cage()
        ret = self.cmd("run", "--", "echo", "a  b", cwd=self.project)
        assert ret.stdout == "a  b\n"

    def test_confined_by(self):
        # The profile is made up: the tests don't run under one.
        self.cage("confined_by = my-editor\n")
        err = io.StringIO()
        with (
            mock.patch.dict(os.environ, self.env, clear=True),
            mock.patch.object(
                launcher, "apparmor_profiles", return_value=["my-editor"]
            ),
            contextlib.redirect_stderr(err),
            pytest.raises(SystemExit),
        ):
            cli.run_command(self.project, ["true"])
        assert "can't start the sandbox" in err.getvalue()

    def test_python_not_visible(self):
        self.write_config(f"[{self.project}]\n")
        os.unlink(self.python)
        os.symlink("/opt/nowhere/bin/python3", self.python)
        ret = self.cmd("run", "true", cwd=self.project)
        self.assert_refused(ret, "won't be visible in the sandbox")

    def test_not_caged(self):
        # Listed in the config is enough, the launcher is not needed.
        self.write_config(f"[{self.project}]\n")
        ret = self.cmd("run", "cat", self.home + "/secret", cwd=self.project)
        assert ret.returncode == 1
        assert "No such file" in ret.stderr
        assert os.path.islink(self.python)

    def test_not_listed(self):
        self.write_config("")
        ret = self.cmd("run", "true", cwd=self.project)
        self.assert_refused(ret, "not listed in the config")
        ret = self.cmd("run", cwd=self.project)
        self.assert_refused(ret, "run: no command given")

    def test_shell(self):
        self.cage()
        ret = subprocess.run(
            [*VENVCAGE_CMD, "shell", "--project", self.project],
            env=self.env,
            input='echo "$BASH_VERSION"; ls ~/secret\n',
            capture_output=True,
            text=True,
            check=False,
        )
        assert ret.stdout.strip()
        assert "secret" not in ret.stdout

    def test_shell_prompt(self):
        self.cage()
        self.env["PROMPT_COMMAND"] = "not_defined_inside"
        ret = subprocess.run(
            [*VENVCAGE_CMD, "run", "--project", self.project, "bash", "-i"],
            env=self.env,
            input="true\n",
            capture_output=True,
            text=True,
            check=False,
        )
        assert "(caged) " in ret.stderr
        assert "not_defined_inside" not in ret.stderr


class TestClean(CagedVenvTestCase):
    def test_clean(self):
        self.cage()
        home = self.venv + "/home"
        assert self.py("print('ran')").stdout == "ran\n"
        assert os.listdir(home)
        ret = self.cmd("clean", self.project)
        assert ret.stdout == f"removed {home}\n"
        assert not os.path.exists(home)

        assert self.py("print('ran')").stdout == "ran\n"
        ret = self.cmd("clean", cwd=self.project)
        assert ret.stdout == f"removed {home}\n"
        ret = self.cmd("clean", cwd=self.project)
        assert ret.returncode == 0
        assert ret.stdout == f"nothing to clean in {self.project}\n"

    def test_all(self):
        other = os.path.join(self.home, "other", ".venv", "home")
        os.makedirs(other)
        os.makedirs(self.venv + "/home")
        self.write_config(f"[{self.project}]\n[~/other]\n[~/gone]\n")
        ret = self.cmd("clean", "--all", cwd=self.tmp)
        assert ret.returncode == 0
        lines = [f"removed {self.venv}/home", f"removed {other}"]
        assert ret.stdout.splitlines() == lines
        assert not os.path.exists(other)

    def test_all_goes_on(self):
        # A project which can't be cleaned doesn't stop the others.
        other = os.path.join(self.home, "other", ".venv", "home")
        os.makedirs(other)
        os.symlink(self.home, self.venv + "/home")
        self.write_config(f"[{self.project}]\n[~/other]\n")
        ret = self.cmd("clean", "--all")
        assert ret.returncode == 1
        assert ret.stdout == f"removed {other}\n"
        assert ret.stderr.count("\n") == 1
        assert ".venv/home is a symlink" in ret.stderr
        assert read(os.path.join(self.home, "secret")) == "x"

    def test_symlinked_home_refused(self):
        self.write_config(f"[{self.project}]\n")
        os.symlink(self.home, self.venv + "/home")
        ret = self.cmd("clean", self.project)
        self.assert_refused(ret, ".venv/home is a symlink")
        assert read(os.path.join(self.home, "secret")) == "x"

    def test_not_listed(self):
        self.write_config("")
        os.makedirs(self.venv + "/home")
        ret = self.cmd("clean", self.project)
        self.assert_refused(ret, "not listed in the config")
        assert os.path.isdir(self.venv + "/home")

    def test_project_and_all(self):
        self.write_config(f"[{self.project}]\n")
        os.makedirs(self.venv + "/home")
        ret = self.cmd("clean", self.project, "--all")
        self.assert_refused(ret, "not both")
        assert os.path.isdir(self.venv + "/home")


class TestVersion(VenvcageTestCase):
    def test_version(self):
        ret = self.cmd("--version")
        assert ret.stdout == f"venvcage {venvcage.__version__}\n"
        assert venvcage.__version__ == metadata.version("venvcage")


class TestCompletion(VenvcageTestCase):
    def complete(self, script, *words):
        code = (
            f"source {script}\n"
            f"COMP_WORDS=({' '.join(words)})\n"
            f"COMP_CWORD={len(words) - 1}\n"
            "_venvcage\n"
            'echo "${COMPREPLY[@]}"\n'
        )
        ret = subprocess.run(
            ["bash", "-c", code], capture_output=True, text=True, check=True
        )
        return ret.stdout.split()

    def test_install(self):
        self.env["XDG_DATA_HOME"] = self.tmp
        ret = self.cmd("completion", "bash", "--install")
        script = os.path.join(
            self.tmp, "bash-completion", "completions", "venvcage"
        )
        assert ret.stdout.strip() == f"wrote {script}"
        assert self.complete(script, "venvcage", "''") == [
            "install",
            "uninstall",
            "sync",
            "list",
            "show",
            "check",
            "clean",
            "run",
            "shell",
            "completion",
        ]
        assert self.complete(script, "venvcage", "li") == ["list"]
        assert self.complete(script, "venvcage", "sync", "''") == ["--dry-run"]
        assert self.complete(script, "venvcage", "clean", "''") == ["--all"]
        assert self.complete(script, "venvcage", "shell", "''") == [
            "--project"
        ]
        assert self.complete(script, "venvcage", "run", "-") == ["--project"]
        assert "bash" in self.complete(script, "venvcage", "run", "bas")
        words = ("venvcage", "run", "--project", "/x", "bas")
        assert "bash" in self.complete(script, *words)
        assert self.complete(script, "venvcage", "run", "make", "''") == []
        assert self.complete(script, "venvcage", "completion", "''") == [
            "bash",
            "--install",
        ]
