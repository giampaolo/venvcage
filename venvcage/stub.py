"""The file venvcage writes in place of .venv/bin/python: the stub."""

import os
import shlex
import sys
import tempfile

from venvcage import launcher
from venvcage.launcher import config_path
from venvcage.launcher import die
from venvcage.launcher import normpath

STUB_MARK = "# venvcage"
STUB = """\
#!/bin/sh
{mark}
export HOME={home}
if [ ! -x {python} ] || [ ! -e {script} ]; then
    echo "venvcage: venvcage is not where it was, run venvcage sync" >&2
    exit 1
fi
exec {python} -I -S {script} --config {config} --run {real} "$0" "$@"
"""


class UnknownStub(ValueError):
    pass


def parse(path):
    if os.path.islink(path) or not os.path.isfile(path):
        return None
    try:
        with open(path, errors="replace") as f:
            lines = f.read().split("\n")
    except OSError as err:
        msg = f"can't read {path}: {err.strerror}"
        raise ValueError(msg) from None
    if lines[1:2] != [STUB_MARK]:
        return None

    try:
        line = next(x for x in lines[2:] if x.startswith("exec "))
        args = shlex.split(line)
        pos = args.index("--run")
        return {
            "python": args[1],
            "launcher": args[4],
            "real": args[pos + 1],
        }
    except (ValueError, IndexError, StopIteration):
        msg = f"can't read the interpreter from {path}"
        raise UnknownStub(msg) from None


def venv_python(project):
    return os.path.join(project, ".venv", "bin", "python")


def venv_status(project):
    if not os.path.isdir(project):
        return "missing"
    python = venv_python(project)
    try:
        stub = parse(python)
    except ValueError:
        return "broken"
    if stub is None:
        return "NOT caged"
    # Written by a venvcage which is somewhere else, or an older one.
    return "caged" if matches(python, make(stub["real"])) else "stale"


def write(python, stub):
    # Through a temp file: the venv always has a working python.
    fd, tmp = tempfile.mkstemp(
        prefix=".python.venvcage-", dir=os.path.dirname(python)
    )
    try:
        with os.fdopen(fd, "w") as f:
            f.write(stub)
            os.fchmod(fd, 0o755)
        os.replace(tmp, python)
    except BaseException:
        os.unlink(tmp)
        raise


def matches(python, stub):
    try:
        with open(python, errors="replace") as f:
            return f.read() == stub and os.access(python, os.X_OK)
    except OSError:
        return False


def make(real):
    python = os.path.realpath(sys.executable)
    script = os.path.abspath(launcher.__file__)
    return STUB.format(
        mark=STUB_MARK,
        python=shlex.quote(python),
        script=shlex.quote(script),
        config=shlex.quote(os.path.abspath(config_path())),
        home=shlex.quote(os.path.abspath(normpath("~"))),
        real=shlex.quote(real),
    )


def inode(project):
    if venv_status(project) not in {"caged", "stale"}:
        return None
    try:
        return os.stat(venv_python(project)).st_ino
    except OSError:
        return None


def python_from_cfg(python):
    venv = os.path.dirname(os.path.dirname(python))
    conf = {}
    try:
        with open(os.path.join(venv, "pyvenv.cfg")) as f:
            for line in f:
                key, _, value = line.partition("=")
                conf[key.strip()] = value.strip()
    except (OSError, UnicodeError):
        return None

    home = conf.get("home", "")
    version = conf.get("version_info", "").split(".")[:2]
    if not os.path.isabs(home) or len(version) != 2:
        return None
    if not all(x.isdecimal() for x in version):
        return None
    path = os.path.realpath(os.path.join(home, "python" + ".".join(version)))
    if not os.path.isfile(path) or not os.access(path, os.X_OK):
        return None
    venv = os.path.realpath(venv)
    if os.path.commonpath([path, venv]) == venv:
        return None
    return path


def recorded_python(python):
    try:
        stub = parse(python)
    except UnknownStub as err:
        # A launcher of ours in another format: ask the venv.
        real = python_from_cfg(python)
        if real is None:
            die(f"{err}, recreate the venv")
        return real
    except ValueError as err:
        die(f"{err}, recreate the venv")
    return None if stub is None else stub["real"]


def real_python(python):
    # Twice: another install may turn the symlink into the launcher
    # between the two checks.
    for _ in range(2):
        real = recorded_python(python)
        if real is not None:
            return real
        try:
            target = os.readlink(python)
        except OSError:
            continue
        if os.path.isabs(target):
            return os.path.realpath(target)
        break

    die(
        f"unsupported venv layout: {python} is not a symlink to an"
        " interpreter outside the venv"
    )
