"""The file venvcage writes in place of .venv/bin/python: the stub."""

import contextlib
import fcntl
import os
import shlex
import shutil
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
exec {python} -I -S {script} {options} --run {real} "$0" "$@"
"""


EMPTY_ZIP = b"PK\x05\x06" + bytes(18)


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
        # A venv made from a caged Python links to its base stub.
        if stub is None and parse(os.path.realpath(python)) is not None:
            return "broken"
    except ValueError:
        return "broken"
    if stub is None:
        return "NOT caged"
    # Written by a venvcage which is somewhere else, or an older one.
    real = stub["real"]
    ok = matches(python, make(real)) and base_matches(project, real)
    return "caged" if ok else "stale"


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


def make(real, project=None):
    python = os.path.realpath(sys.executable)
    script = os.path.abspath(launcher.__file__)
    options = ["--config", os.path.abspath(config_path())]
    # The base stub is started by other paths than its own.
    if project is not None:
        options += ["--project", project]
    return STUB.format(
        mark=STUB_MARK,
        python=shlex.quote(python),
        script=shlex.quote(script),
        options=shlex.join(options),
        home=shlex.quote(os.path.abspath(normpath("~"))),
        real=shlex.quote(real),
    )


def base_links(project, real):
    # What the interpreter looks for next to itself: stdlib, headers,
    # libraries. /usr holds the whole system, so there only the
    # directories named after the interpreter. lib is never a link
    # itself: the stdlib zip goes in it.
    base = launcher.base_dir(project)
    prefix = os.path.dirname(os.path.dirname(real))
    names = ["lib", "lib64", "include", "share"]
    if prefix == "/usr":
        names = [os.path.join(x, os.path.basename(real)) for x in names]
    else:
        names = ["include", "share"]
        for x in ("lib", "lib64"):
            path = os.path.join(prefix, x)
            if os.path.isdir(path):
                names += [os.path.join(x, y) for y in os.listdir(path)]
    return {
        os.path.join(base, x): os.path.join(prefix, x)
        for x in names
        if os.path.exists(os.path.join(prefix, x))
    }


def links_match(links):
    return all(
        os.path.islink(link) and os.readlink(link) == target
        for link, target in links.items()
    )


def zips_match(project, real):
    zips = launcher.stdlib_zips(project, real)
    return all(os.path.isfile(x) for x in zips)


def base_matches(project, real):
    path = launcher.base_python(project, real)
    links = base_links(project, real)
    return (
        links_match(links)
        and zips_match(project, real)
        and matches(path, make(real, project))
    )


@contextlib.contextmanager
def locked(project):
    # One install at a time: it writes more than one file.
    fd = os.open(os.path.join(project, ".venv"), os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def write_base(project, real):
    path = launcher.base_python(project, real)
    links = base_links(project, real)
    if not links_match(links) or not zips_match(project, real):
        # The first time, or the interpreter changed: start over.
        remove_base(project)
        for link, target in links.items():
            os.makedirs(os.path.dirname(link), exist_ok=True)
            os.symlink(target, link)
        for zip in launcher.stdlib_zips(project, real):
            # The interpreter may come with a real one.
            if not os.path.lexists(zip):
                with open(zip, "wb") as f:
                    f.write(EMPTY_ZIP)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write(path, make(real, project))


def remove_base(project):
    base = launcher.base_dir(project)
    if os.path.lexists(base):
        shutil.rmtree(base)

    # The directories it was in, unless another project has its own.
    top = os.path.dirname(normpath(launcher.BASE_ROOT))
    path = os.path.dirname(base)
    while path != top and os.path.isdir(path) and not os.listdir(path):
        os.rmdir(path)
        path = os.path.dirname(path)


def base_projects():
    root = normpath(launcher.BASE_ROOT)
    found = []
    for path, dirs, _ in os.walk(root):
        base = os.path.join(path, "base")
        if os.path.isdir(os.path.join(base, "bin")) and path != root:
            # A link could lead to the files of something else.
            if not os.path.islink(base):
                found.append(path[len(root) :])
            dirs.remove("base")
    return found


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
            return die(f"{err}, recreate the venv")
        return real
    except ValueError as err:
        return die(f"{err}, recreate the venv")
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
            real = os.path.realpath(target)
            try:
                stub = parse(real)
            except ValueError as err:
                return die(str(err))
            if stub is not None:
                return die(
                    f"{python} links to a caged Python, recreate the venv"
                )
            return real
        break

    return die(
        f"unsupported venv layout: {python} is not a symlink to an"
        " interpreter outside the venv"
    )
