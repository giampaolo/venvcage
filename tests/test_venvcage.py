import contextlib
import glob
import io
import os
import shutil
import subprocess
import sys
import tempfile

import pytest

import venvcage


class TestConfig:
    def test_project_conf(self):
        config = {
            "defaults": {"ro": ["/opt/tools"], "confined_by": ["foo"]},
            "/p/proj/": {
                "rw": ["/data"],
                "confined_by": ["bar"],
                "host_pids": True,
            },
            "/p/a/../other": {},
        }
        home = os.path.expanduser("~")
        uv = [home + "/.cache/uv", home + "/.local/share/uv/python"]
        drop = list(venvcage.DEFAULT_DROP_ENV)
        assert venvcage.project_conf(config, "/p/proj") == {
            "ro": [*uv, "/p/proj/.git", "/opt/tools"],
            "rw": ["/data"],
            "confined_by": ["foo", "bar"],
            "drop_env": drop,
            "keep_env": [],
            "host_pids": True,
            "persistent_home": True,
        }
        assert venvcage.project_conf(config, "/p/other") == {
            "ro": [*uv, "/p/other/.git", "/opt/tools"],
            "rw": [],
            "confined_by": ["foo"],
            "drop_env": drop,
            "keep_env": [],
            "host_pids": False,
            "persistent_home": True,
        }
        assert venvcage.project_conf(config, "/p/nope") is None

    def test_filter_env(self):
        environ = {"PATH": "/bin", "MY_TOKEN": "x", "OTHER_TOKEN": "y"}
        assert venvcage.filter_env(environ, [], []) == environ
        env = venvcage.filter_env(environ, ["*token*"], ["OTHER_TOKEN"])
        assert env == {"PATH": "/bin", "OTHER_TOKEN": "y"}
        assert venvcage.filter_env(environ, ["*"], ["PATH"]) == {
            "PATH": "/bin"
        }

    def load(self, text=None):
        tmp = tempfile.mkdtemp()
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = tmp
        try:
            if text is not None:
                with open(venvcage.config_path(), "w") as f:
                    f.write(text)
            else:
                assert venvcage.load_config() == {}
                venvcage.add_project("/p/proj")
            return venvcage.load_config()
        finally:
            shutil.rmtree(tmp)
            if old is None:
                del os.environ["XDG_CONFIG_HOME"]
            else:
                os.environ["XDG_CONFIG_HOME"] = old

    def test_no_config_file(self):
        assert self.load() == {"/p/proj": {}}

    def test_load_config(self):
        text = (
            "[defaults]\n"
            "ro = ~/.cache/uv\n"
            "     /opt/my tools\n"
            "\n"
            "[~/src/proj]\n"
            "host_pids = true\n"
            "confined_by = my-editor\n"
        )
        assert self.load(text) == {
            "defaults": {"ro": ["~/.cache/uv", "/opt/my tools"]},
            "~/src/proj": {"host_pids": True, "confined_by": ["my-editor"]},
        }

    def test_bad_config(self):
        bad = ("[p]\nfoo = 1\n", "[p]\nhost_pids = maybe\n", "ro = /x\n")
        for text in bad:
            with pytest.raises(SystemExit):
                self.load(text)

    def test_bad_config_message(self):
        bad = {
            "ro = /x\n": "line 1: no [section] before it",
            "[p]\nfoo\n": "line 2: can't parse 'foo'",
            "[p]\n[p]\n": "line 2: [p] is there twice",
            "[p]\nro = 1\nro = 2\n": "line 3: ro is there twice in [p]",
        }
        for text, msg in bad.items():
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                with pytest.raises(SystemExit):
                    self.load(text)
            assert stderr.getvalue().endswith(f"venvcage.conf: {msg}\n")
            assert stderr.getvalue().count("\n") == 1


class TTY(io.StringIO):
    def isatty(self):
        return True


class TestColor:
    def test_color(self):
        old = os.environ.pop("NO_COLOR", None)
        try:
            red = venvcage.color("x", venvcage.RED, TTY())
            assert red == "\033[31mx\033[0m"
            assert venvcage.color("x", venvcage.RED, io.StringIO()) == "x"
            os.environ["NO_COLOR"] = "1"
            assert venvcage.color("x", venvcage.RED, TTY()) == "x"
        finally:
            del os.environ["NO_COLOR"]
            if old is not None:
                os.environ["NO_COLOR"] = old


class TestAppArmor:
    def test_parse_label(self):
        parse = venvcage.parse_apparmor_label
        assert parse("unconfined") == ["unconfined"]
        assert parse("foo (enforce)") == ["foo"]
        assert parse("foo//&bar (enforce)") == ["foo", "bar"]
        assert parse("foo (complain)") == []
        assert parse("foo//&bar (mixed)") == []


class TestBwrapArgs:
    def setup_method(self):
        self.tmp = tempfile.mkdtemp()
        self.project = os.path.join(self.tmp, "proj")
        self.extra = os.path.join(self.tmp, "extra")
        bin = os.path.join(self.project, ".venv", "bin")
        os.makedirs(bin)
        os.makedirs(self.extra)
        for name in ("python", "pytest"):
            open(os.path.join(bin, name), "w").close()
        os.symlink("python", os.path.join(bin, "python3"))

    def teardown_method(self):
        shutil.rmtree(self.tmp)

    def pairs(self, args, flag):
        return [
            (args[i + 1], args[i + 2]) for i, a in enumerate(args) if a == flag
        ]

    def test_host_pids(self):
        conf = {"ro": [], "rw": [], **venvcage.CONFIG_BOOLS}
        args = venvcage.bwrap_args(
            self.project, "/usr/bin/python3", conf, self.tmp, "/", None
        )
        assert "--unshare-pid" in args
        conf["host_pids"] = True
        args = venvcage.bwrap_args(
            self.project, "/usr/bin/python3", conf, self.tmp, "/", None
        )
        assert "--unshare-pid" not in args

    def test_binds(self):
        p = self.project
        pycache = os.path.join(self.tmp, "pyc")
        conf = {"ro": [self.extra, "/nonexistent"], "rw": []}
        conf.update(venvcage.CONFIG_BOOLS)
        args = venvcage.bwrap_args(
            p, "/usr/bin/python3", conf, "/home/x", "/", pycache
        )
        ro = self.pairs(args, "--ro-bind")
        rw = self.pairs(args, "--bind")
        assert ("/usr", "/usr") in ro
        bin = p + "/.venv/bin"
        assert self.pairs(args, "--symlink")[-2:] == [
            ("/usr/bin/python3", bin + "/python"),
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
        assert "--unshare-ipc" in args
        assert self.pairs(args, "--bind-try") == [(pycache + p, pycache + p)]
        assert os.path.isdir(pycache + p)
        assert args[args.index("--tmpfs") + 1] == "/tmp"
        assert "/home/x" in args
        assert args[args.index("--chdir") + 1] == p
        assert args[-1] == "--"
        assert args.index("--tmpfs") < args.index("--bind")


def can_sandbox():
    if shutil.which("bwrap") is None:
        return False
    cmd = ["bwrap", "--ro-bind", "/", "/", "--unshare-pid", "true"]
    ret = subprocess.run(cmd, capture_output=True, check=False)
    return ret.returncode == 0


@pytest.mark.skipif(not can_sandbox(), reason="bwrap can't run here")
class TestSandbox:
    def setup_method(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        self.project = os.path.join(self.home, "my proj")
        os.makedirs(os.path.join(self.home, ".config"))
        os.makedirs(self.project)
        with open(os.path.join(self.home, "secret"), "w") as f:
            f.write("x")
        venv = os.path.join(self.project, ".venv")
        # Not sys.executable: it may be a venv the sandbox can't see.
        base = os.path.realpath(sys.executable)
        subprocess.run([base, "-m", "venv", "--without-pip", venv], check=True)
        self.python = os.path.join(venv, "bin", "python")
        self.stdlib_layout = os.path.join(self.tmp, "stdlib-bin")
        shutil.copytree(
            os.path.join(venv, "bin"), self.stdlib_layout, symlinks=True
        )
        # Same layout as a venv made by uv.
        real = os.path.realpath(self.python)
        for name in os.listdir(os.path.join(venv, "bin")):
            if "thon" in name:
                os.unlink(os.path.join(venv, "bin", name))
        os.symlink(real, self.python)
        os.symlink("python", self.python + "3")
        self.config = os.path.join(self.home, ".config", "venvcage.conf")
        self.env = dict(os.environ, HOME=self.home)
        self.env.pop("XDG_CONFIG_HOME", None)
        self.env.pop("PYTHONPYCACHEPREFIX", None)

    def teardown_method(self):
        shutil.rmtree(self.tmp)

    def write_config(self, text):
        # The interpreter running the tests may live outside /usr.
        prefix = sys.base_prefix
        ro = [prefix, os.path.realpath(prefix)]
        defaults = f"[defaults]\nro = {ro[0]}\n     {ro[1]}\n"
        with open(self.config, "w") as f:
            f.write(defaults + text)

    def install(self):
        return subprocess.run(
            [sys.executable, venvcage.__file__, "install", self.project],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def py(self, code, exe=None, cwd=None):
        return subprocess.run(
            [exe or self.python, "-c", code],
            env=self.env,
            cwd=cwd or self.project,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_isolation(self):
        self.write_config(f"[{self.project}]\n")
        assert self.install().returncode == 0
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

    def test_launcher_is_protected(self):
        self.write_config(f"[{self.project}]\n")
        self.install()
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
        with open(self.python) as f:
            assert f.read().split("\n")[1] == venvcage.STUB_MARK

    def test_secret_env_dropped(self):
        self.env.update(
            GITHUB_TOKEN="x", MY_API_KEY="x", FOO="y", OTHER_KEY="z"
        )
        self.write_config(
            f"[{self.project}]\n"
            "drop_env = *TOKEN*\n           *key*\n"
            "keep_env = OTHER_KEY\n"
        )
        assert self.install().returncode == 0
        code = (
            "import os\n"
            "names = ('GITHUB_TOKEN', 'MY_API_KEY', 'FOO', 'OTHER_KEY')\n"
            "print([os.environ.get(name) for name in names])\n"
        )
        assert self.py(code).stdout == "[None, None, 'y', 'z']\n"

    def test_builtin_defaults(self):
        os.mkdir(os.path.join(self.project, ".git"))
        self.env["MY_TOKEN"] = "x"
        self.write_config(f"[{self.project}]\n")
        assert self.install().returncode == 0
        ret = self.py("open('.git/f', 'w')")
        assert "Read-only file system" in ret.stderr
        code = "import os; print(os.environ.get('MY_TOKEN'))"
        assert self.py(code).stdout == "None\n"

    def test_builtin_defaults_off(self):
        os.mkdir(os.path.join(self.project, ".git"))
        self.env["MY_TOKEN"] = "x"
        self.write_config(f"[{self.project}]\nrw = .git\nkeep_env = my_*\n")
        assert self.install().returncode == 0
        code = "import os; open('.git/f', 'w'); print(os.environ['MY_TOKEN'])"
        assert self.py(code).stdout == "x\n"

    def test_home(self):
        # Not the real one, but it persists: it's .venv/home.
        self.write_config(f"[{self.project}]\n")
        assert self.install().returncode == 0
        code = (
            "import os\n"
            "print(sorted(os.listdir(os.path.expanduser('~'))))\n"
            "open(os.path.expanduser('~/kept'), 'w').close()\n"
        )
        assert self.py(code).stdout == "['.cache', 'my proj']\n"
        assert self.py(code).stdout == "['.cache', 'kept', 'my proj']\n"
        assert os.path.exists(self.project + "/.venv/home/kept")
        assert not os.path.exists(self.home + "/kept")

    def test_symlinked_home_refused(self):
        self.write_config(f"[{self.project}]\n")
        assert self.install().returncode == 0
        os.symlink(self.home, self.project + "/.venv/home")
        ret = self.py("import os; print(os.listdir(os.path.expanduser('~')))")
        assert ret.returncode == 1
        assert ret.stdout == ""
        assert ".venv/home is a symlink" in ret.stderr

    def test_home_not_persistent(self):
        self.write_config(f"[{self.project}]\npersistent_home = false\n")
        assert self.install().returncode == 0
        code = (
            "import os, sys\n"
            "print(os.listdir(os.path.expanduser('~')), sys.pycache_prefix)\n"
            "open(os.path.expanduser('~/kept'), 'w').close()\n"
        )
        assert self.py(code).stdout == "['my proj'] None\n"
        assert self.py(code).stdout == "['my proj'] None\n"
        assert not os.path.exists(self.project + "/.venv/home")

    def test_pycache(self):
        # .venv is read-only: the .pyc files go in the sandbox's home.
        venv = os.path.join(self.project, ".venv")
        site = glob.glob(os.path.join(venv, "lib", "*", "site-packages"))[0]
        with open(os.path.join(site, "somepkg.py"), "w") as f:
            f.write("x = 1\n")
        self.write_config(f"[{self.project}]\n")
        assert self.install().returncode == 0

        prefix = self.home + "/.cache/pycache"
        code = "import sys, somepkg; print(sys.pycache_prefix)"
        assert self.py(code).stdout == prefix + "\n"
        saved = venv + "/home/.cache/pycache" + site
        assert glob.glob(saved + "/somepkg.*.pyc")

    def test_writable_launcher_refused(self):
        repo = os.path.dirname(os.path.abspath(venvcage.__file__))
        self.write_config(f"[{self.project}]\n")
        assert self.install().returncode == 0
        self.write_config(f"[{self.project}]\nrw = {repo}\n")
        ret = self.py("print('ran')")
        assert ret.returncode == 1
        assert ret.stdout == ""
        assert "venvcage.py would be writable" in ret.stderr

    def test_writable_config_refused(self):
        self.write_config(f"[{self.project}]\n")
        assert self.install().returncode == 0
        self.write_config(f"[{self.project}]\nrw = {self.home}/.config\n")
        ret = self.py("print('ran')")
        assert ret.returncode == 1
        assert ret.stdout == ""
        assert "venvcage.conf would be writable" in ret.stderr

    def test_bwrap_not_from_path(self):
        self.write_config("")
        assert self.install().returncode == 0
        fake = os.path.join(self.tmp, "fake")
        os.mkdir(fake)
        with open(os.path.join(fake, "bwrap"), "w") as f:
            f.write("#!/bin/sh\necho hijacked\n")
        os.chmod(os.path.join(fake, "bwrap"), 0o755)
        self.env["PATH"] = fake + os.pathsep + self.env["PATH"]

        assert self.py("print('ran')").stdout == "ran\n"

    def test_install_adds_project(self):
        self.write_config("")
        assert self.install().returncode == 0
        assert self.install().returncode == 0
        with open(self.config) as f:
            lines = f.read().split("\n")
        assert lines[-3:] == ["", "[~/my proj]", ""]
        assert lines.count("[~/my proj]") == 1
        assert self.py("print('ran')").stdout == "ran\n"

    def test_install_adds_defaults(self):
        assert self.install().returncode == 0
        with open(self.config) as f:
            text = f.read()
        assert text == "[~/my proj]\n"

    def test_install_blank_config(self):
        with open(self.config, "w") as f:
            f.write("\n\n")
        assert self.install().returncode == 0
        with open(self.config) as f:
            text = f.read()
        assert text == "[~/my proj]\n"

    def test_install_uv_python(self):
        # A Python downloaded by uv: visible with no config.
        bin = os.path.join(self.home, ".local/share/uv/python/cpython/bin")
        os.makedirs(bin)
        real = os.path.join(bin, "python3")
        shutil.copy(os.path.realpath(self.python), real)
        os.unlink(self.python)
        os.symlink(real, self.python)

        ret = self.install()
        assert ret.stderr == ""
        with open(self.config) as f:
            assert f.read() == "[~/my proj]\n"

    def test_install_keeps_defaults(self):
        self.write_config("")
        assert self.install().returncode == 0
        with open(self.config) as f:
            assert "~/.cache/uv" not in f.read()

    def test_confined_by(self):
        profiles = venvcage.apparmor_profiles()
        if not profiles:
            pytest.skip("no AppArmor")
        text = f"[{self.project}]\nconfined_by = {profiles[0]}\n"
        self.write_config(text)
        assert self.install().returncode == 0
        secret = os.path.join(self.home, "secret")
        code = f"import sys; print(sys.prefix); print(open({secret!r}).read())"
        ret = self.py(code)
        venv = os.path.dirname(os.path.dirname(self.python))
        assert ret.stdout.split("\n")[:2] == [venv, "x"]

    def test_run_not_listed(self):
        self.write_config(f"[{self.project}]\n")
        self.install()
        self.write_config("")
        ret = self.py("print('ran')")
        assert ret.returncode == 1
        assert ret.stdout == ""
        assert "not listed" in ret.stderr

    def test_list(self):
        other = os.path.join(self.home, "other")
        os.makedirs(os.path.join(other, ".venv", "bin"))
        self.write_config(f"[{self.project}]\n[~/other]\n[~/gone]\n")
        self.install()
        ret = subprocess.run(
            [sys.executable, venvcage.__file__, "list"],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        rows = [line.split("  ", 1) for line in ret.stdout.splitlines()]
        rows = [[key, status.strip()] for key, status in rows]
        assert rows == [
            [self.project, "caged"],
            ["~/other", "NOT caged"],
            ["~/gone", "missing"],
        ]

    def test_show(self):
        self.write_config(f"[{self.project}]\nro = /sys\nhost_pids = true\n")
        ret = subprocess.run(
            [sys.executable, venvcage.__file__, "show", self.project],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        lines = ret.stdout.splitlines()
        assert lines[0] == "[~/my proj]"
        assert "ro = ~/.cache/uv" in lines
        assert "     ~/my proj/.git" in lines
        assert "     /sys" in lines
        assert "rw =" in lines
        assert "drop_env = *TOKEN*" in lines
        assert lines[-2:] == ["host_pids = true", "persistent_home = true"]

    def test_show_warnings(self):
        self.write_config(
            f"[{self.project}]\n"
            "ro = ~/.cache/uv\n     /nonexistent\n     /usr/share\n"
            "rw = /usr/share\n"
        )
        ret = subprocess.run(
            [sys.executable, venvcage.__file__, "show", self.project],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert ret.stdout.count("~/.cache/uv") == 1
        assert ret.stderr.splitlines() == [
            "warning: ro = ~/.cache/uv is built in, no need to list it",
            "warning: ro = /nonexistent doesn't exist, it's skipped",
            "warning: /usr/share is both ro and rw, it's read-only",
        ]

    def check(self):
        return subprocess.run(
            [sys.executable, venvcage.__file__, "check"],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_check(self):
        os.makedirs(os.path.join(self.home, "other", ".venv", "bin"))
        self.write_config(f"[{self.project}]\nro = /nonexistent\n[~/other]\n")
        self.install()
        ret = self.check()
        assert ret.returncode == 0
        rows = [line.split("  ", 1) for line in ret.stdout.splitlines()]
        rows = [[key, status.strip()] for key, status in rows]
        assert rows == [[self.project, "ok"], ["~/other", "NOT caged"]]
        warning = f"warning: {self.project}: ro = /nonexistent doesn't exist"
        assert warning + ", it's skipped" in ret.stderr.splitlines()

    def test_check_failed(self):
        self.write_config(f"[{self.project}]\n")
        self.install()
        os.symlink(self.home, self.project + "/.venv/home")
        ret = self.check()
        assert ret.returncode == 1
        assert ret.stdout.startswith(f"{self.project}  failed: ")
        assert ".venv/home is a symlink" in ret.stdout

    def test_check_launcher_gone(self):
        self.write_config(f"[{self.project}]\n")
        self.install()
        with open(self.python) as f:
            stub = f.read()
        launcher = os.path.realpath(sys.executable)
        with open(self.python, "w") as f:
            f.write(stub.replace(f"exec {launcher} ", "exec /gone/python3 "))
        ret = self.check()
        assert ret.returncode == 1
        assert (
            ret.stdout
            == f"{self.project}  failed: the launcher's Python is gone"
            " (/gone/python3), run venvcage install again\n"
        )

    def test_list_broken_stub(self):
        self.write_config(f"[{self.project}]\n")
        self.install()
        with open(self.python, "w") as f:
            f.write(f"#!/bin/sh\n{venvcage.STUB_MARK}\nexec nothing\n")
        ret = subprocess.run(
            [sys.executable, venvcage.__file__, "list"],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert ret.returncode == 0
        assert ret.stdout.split("  ", 1) == [self.project, "broken\n"]

    def test_bind_over_venv_refused(self):
        venv = os.path.dirname(os.path.dirname(self.python))
        link = os.path.join(self.home, "link")
        os.symlink(self.project, link)
        for path in (self.project, self.home, venv + "/lib", link):
            self.write_config(f"[{self.project}]\nrw = {path}\n")
            ret = self.install()
            assert ret.returncode == 1
            assert "rw" in ret.stderr
            assert os.path.islink(self.python)

        self.write_config(f"[{self.project}]\n")
        self.install()
        self.write_config(f"[{self.project}]\nro = {self.home}\n")
        ret = self.py("print('ran')")
        assert ret.returncode == 1
        assert ret.stdout == ""
        assert "ro" in ret.stderr

    def test_nested_binds(self):
        # A path inside another keeps its own mode.
        os.makedirs(os.path.join(self.home, "data/secret"))
        os.makedirs(os.path.join(self.home, "docs/out"))
        self.write_config(
            f"[{self.project}]\n"
            f"rw = {self.home}/data\n     {self.home}/docs/out\n"
            f"ro = {self.home}/data/secret\n     {self.home}/docs\n"
        )
        assert self.install().returncode == 0

        code = "open({!r} + '/f', 'w'); print('wrote')"
        ret = self.py(code.format(self.home + "/data/secret"))
        assert "Read-only file system" in ret.stderr
        assert self.py(code.format(self.home + "/data")).stdout == "wrote\n"
        ret = self.py(code.format(self.home + "/docs"))
        assert "Read-only file system" in ret.stderr
        ret = self.py(code.format(self.home + "/docs/out"))
        assert ret.stdout == "wrote\n"

    def test_relative_bind(self):
        # Relative to the project.
        os.mkdir(os.path.join(self.project, "locked"))
        self.write_config(f"[{self.project}]\nro = locked\n")
        assert self.install().returncode == 0
        ret = self.py("open('locked/f', 'w')")
        assert "Read-only file system" in ret.stderr

    def test_bind_through_symlink_refused(self):
        path = os.path.join(self.project, "later")
        self.write_config(f"[{self.project}]\nro = {path}\n")
        assert self.install().returncode == 0

        # What sandboxed code could do. /dev/shm is empty inside.
        os.symlink(os.path.relpath("/dev/shm", self.project), path)
        with tempfile.NamedTemporaryFile(dir="/dev/shm") as f:
            ret = self.py(f"import os; print(os.path.exists({f.name!r}))")
        assert ret.returncode == 1
        assert ret.stdout == ""
        assert "symlink" in ret.stderr

    def test_stdlib_layout_refused(self):
        self.write_config(f"[{self.project}]\n")
        bin = os.path.dirname(self.python)
        shutil.rmtree(bin)
        shutil.copytree(self.stdlib_layout, bin, symlinks=True)
        ret = self.install()
        assert ret.returncode == 1
        assert "layout" in ret.stderr
        assert os.path.islink(self.python)

    def test_interpreter_not_visible(self):
        with open(self.config, "w") as f:
            f.write(f"[{self.project}]\n")
        os.unlink(self.python)
        os.symlink(os.path.join(self.home, "secret"), self.python)
        ret = self.install()
        assert ret.returncode == 1
        assert "visible" in ret.stderr
        assert os.path.islink(self.python)

    def test_symlinked_venv_refused(self):
        self.write_config(f"[{self.project}]\n")
        venv = os.path.dirname(os.path.dirname(self.python))
        os.rename(venv, venv + ".real")
        os.symlink(".venv.real", venv)
        ret = self.install()
        assert ret.returncode == 1
        assert "symlink" in ret.stderr
        assert os.path.islink(self.python)

    def test_venv_swapped_for_symlink(self):
        self.write_config(f"[{self.project}]\n")
        self.install()
        venv = os.path.dirname(os.path.dirname(self.python))
        os.rename(venv, venv + ".real")
        os.symlink(".venv.real", venv)
        ret = self.py("print('ran')")
        assert ret.returncode == 1
        assert ret.stdout == ""
        assert "symlink" in ret.stderr

    def test_install_again(self):
        self.write_config(f"[{self.project}]\n")
        self.install()
        with open(self.python) as f:
            stub = f.read()
        with open(self.python, "w") as f:
            f.write(stub.replace(venvcage.__file__, "/moved/venvcage.py"))
        assert self.py("print('ran')").returncode != 0
        assert self.install().returncode == 0
        with open(self.python) as f:
            assert f.read() == stub
        assert self.py("print('ran')").stdout == "ran\n"

    def test_uninstall(self):
        self.write_config(f"[{self.project}]\n")
        real = os.readlink(self.python)
        cmd = [sys.executable, venvcage.__file__, "uninstall", self.project]
        ret = subprocess.run(
            cmd, env=self.env, capture_output=True, text=True, check=False
        )
        assert ret.returncode == 1
        assert "not installed" in ret.stderr

        self.install()
        subprocess.run(cmd, env=self.env, check=True)
        assert os.readlink(self.python) == real
        code = f"import os; print(os.path.exists({self.home + '/secret'!r}))"
        assert self.py(code).stdout == "True\n"
        with open(self.config) as f:
            assert f"[{self.project}]" in f.read()

    def test_no_venv(self):
        os.mkdir(os.path.join(self.tmp, "empty"))
        for name in ("install", "uninstall"):
            cmd = [sys.executable, venvcage.__file__, name, "empty"]
            ret = subprocess.run(
                cmd,
                env=self.env,
                cwd=self.tmp,
                capture_output=True,
                text=True,
                check=False,
            )
            assert ret.returncode == 1
            assert ret.stderr == f"venvcage: no .venv in {self.tmp}/empty\n"
        assert not os.path.exists(self.config)


class TestCompletion:
    def setup_method(self):
        self.tmp = tempfile.mkdtemp()

    def teardown_method(self):
        shutil.rmtree(self.tmp)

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
        ret = subprocess.run(
            [sys.executable, venvcage.__file__]
            + ["completion", "bash", "--install"],
            env=dict(os.environ, XDG_DATA_HOME=self.tmp),
            capture_output=True,
            text=True,
            check=True,
        )
        script = os.path.join(
            self.tmp, "bash-completion", "completions", "venvcage"
        )
        assert ret.stdout.strip() == f"wrote {script}"
        assert self.complete(script, "venvcage", "''") == [
            "install",
            "uninstall",
            "list",
            "show",
            "check",
            "completion",
        ]
        assert self.complete(script, "venvcage", "li") == ["list"]
        assert self.complete(script, "venvcage", "completion", "''") == [
            "bash",
            "--install",
        ]
