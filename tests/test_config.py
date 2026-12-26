"""Tests for the config file."""

import configparser
import contextlib
import io
import os
from unittest import mock

import pytest

from venvcage import cli
from venvcage import launcher

from . import VenvcageTestCase
from . import parse_rows
from . import write


class TestConfig(VenvcageTestCase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, XDG_CONFIG_HOME=self.tmp)
        self.enterContext(env)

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
        drop = list(launcher.DEFAULT_DROP_ENV)
        assert launcher.project_conf(config, "/p/proj") == {
            "ro": [*uv, "/p/proj/.git", "/opt/tools"],
            "rw": ["/data"],
            "confined_by": ["foo", "bar"],
            "drop_env": drop,
            "keep_env": [],
            "host_pids": True,
            "persistent_home": True,
            "network": True,
        }
        assert launcher.project_conf(config, "/p/other") == {
            "ro": [*uv, "/p/other/.git", "/opt/tools"],
            "rw": [],
            "confined_by": ["foo"],
            "drop_env": drop,
            "keep_env": [],
            "host_pids": False,
            "persistent_home": True,
            "network": True,
        }
        assert launcher.project_conf(config, "/p/nope") is None

    def load(self, text):
        write(launcher.config_path(), text)
        return launcher.load_config()

    def test_no_config_file(self):
        assert launcher.load_config() == {}
        cli.add_project("/p/proj")
        assert launcher.load_config() == {"/p/proj": {}}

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
        bad = ("[/p]\nfoo = 1\n", "[/p]\nhost_pids = maybe\n", "ro = /x\n")
        for text in bad:
            with self.subTest(text=text), pytest.raises(SystemExit):
                self.load(text)

    def test_confined_by_unconfined(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), pytest.raises(SystemExit):
            self.load("[/p]\nconfined_by = my-editor\n  unconfined\n")
        assert "would turn the sandbox off" in err.getvalue()

    def test_not_utf8(self):
        with open(os.path.join(self.tmp, "venvcage.conf"), "wb") as f:
            f.write(b"\xff\xfe")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), pytest.raises(SystemExit):
            launcher.load_config()
        assert "is not valid UTF-8" in err.getvalue()

    def test_utf8_in_any_locale(self):
        write(os.path.join(self.tmp, "venvcage.conf"), "# è\n[~/x]\n")
        self.env.update(
            XDG_CONFIG_HOME=self.tmp,
            LC_ALL="C",
            PYTHONUTF8="0",
            PYTHONCOERCECLOCALE="0",
        )
        ret = self.cmd("list")
        assert ret.returncode == 0
        assert parse_rows(ret.stdout) == [["~/x", "missing"]]

    def test_parsing_error_repr(self):
        # Older Pythons give the repr() of the line.
        err = configparser.ParsingError("x")
        err.append(2, repr("foo\n"))
        assert launcher.config_error(err) == "line 2: can't parse 'foo'"

    def test_bad_config_message(self):
        bad = {
            "ro = /x\n": "line 1: no [section] before it",
            "[p]\nfoo\n": "line 2: can't parse 'foo'",
            "[p]\n[p]\n": "line 2: [p] is there twice",
            "[p]\nro = 1\nro = 2\n": "line 3: ro is there twice in [p]",
            "[p]\n": "[p] must be an absolute path, or start with ~",
        }
        for text, msg in bad.items():
            with self.subTest(text=text):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    with pytest.raises(SystemExit):
                        self.load(text)
                assert stderr.getvalue().endswith(f"venvcage.conf: {msg}\n")
                assert stderr.getvalue().count("\n") == 1
