"""The venvcage commands: install, uninstall, sync, list, show, check,
clean, run, shell, completion.

What the venvcage command runs. The launcher in .venv/bin/python
doesn't load this file.
"""

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tempfile

import venvcage
from venvcage import __version__
from venvcage import launcher
from venvcage.launcher import BOLD
from venvcage.launcher import CONFIG_BOOLS
from venvcage.launcher import CONFIG_LISTS
from venvcage.launcher import CYAN
from venvcage.launcher import DEFAULT_RO
from venvcage.launcher import GREEN
from venvcage.launcher import RED
from venvcage.launcher import YELLOW
from venvcage.launcher import check_binds
from venvcage.launcher import check_launcher
from venvcage.launcher import check_venv
from venvcage.launcher import color
from venvcage.launcher import config_path
from venvcage.launcher import confined
from venvcage.launcher import die
from venvcage.launcher import error
from venvcage.launcher import exec_bwrap
from venvcage.launcher import filter_env
from venvcage.launcher import load_config
from venvcage.launcher import normpath
from venvcage.launcher import project_conf
from venvcage.launcher import resolve_paths
from venvcage.launcher import sandbox_conf

STUB_MARK = "# venvcage"
STUB = """\
#!/bin/sh
{mark}
if [ ! -x {python} ] || [ ! -e {script} ]; then
    echo "venvcage: venvcage is not where it was, run venvcage sync" >&2
    exit 1
fi
exec {python} -I -S {script} --run {real} "$0" "$@"
"""

COMPLETION = """\
_venvcage() {
    local cur=${COMP_WORDS[COMP_CWORD]}
    local words=
    if [ "$COMP_CWORD" -eq 1 ]; then
        words="install uninstall sync list show check clean"
        words+=" run shell completion"
    elif [[ "${COMP_WORDS[1]}" = @(install|uninstall|show) ]]; then
        compopt -o dirnames
    elif [ "${COMP_WORDS[1]}" = clean ]; then
        words="--all"
        compopt -o dirnames
    elif [[ "${COMP_WORDS[1]}" = @(run|shell) ]]; then
        local cmd=${COMP_WORDS[1]}
        local first=2
        if [ "${COMP_WORDS[2]}" = --project ]; then
            first=4
        fi
        if [ "$COMP_CWORD" -eq 3 ] && [ "$first" -eq 4 ]; then
            compopt -o dirnames
        elif [ "$COMP_CWORD" -ne 2 ] && [ "$cmd" = shell ]; then
            :
        elif [ "$cmd" = run ] && [ "$COMP_CWORD" -gt "$first" ]; then
            compopt -o default
        elif [ "$cmd" = shell ] || [[ "$cur" = -* ]]; then
            words="--project"
        else
            mapfile -t COMPREPLY < <(compgen -c -- "$cur")
            return
        fi
    elif [ "${COMP_WORDS[1]}" = sync ]; then
        words="--dry-run"
    elif [ "${COMP_WORDS[1]}" = completion ]; then
        words="bash --install"
    fi
    mapfile -t COMPREPLY < <(compgen -W "$words" -- "$cur")
}
complete -F _venvcage venvcage
"""

COMMAND = None
PROJECT = None
INSTALL = False
DRY_RUN = False
ALL = False
RUN_CMD = []


# =====================================================================
# Utils
# =====================================================================


def warn(msg):
    prefix = color("warning:", YELLOW, sys.stderr)
    print(f"{prefix} {msg}", file=sys.stderr)


def tilde(path):
    home = normpath("~")
    if path.startswith(home + "/"):
        path = "~" + path[len(home) :]
    return path


# =====================================================================
# Config
# =====================================================================


def add_project(project):
    path = config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+") as f:
        f.seek(0)
        text = f.read().rstrip()
        f.seek(0)
        f.truncate()
        sep = "\n\n" if text else ""
        f.write(f"{text}{sep}[{tilde(project)}]\n")


def find_section(lines, project):
    headers = [i for i, line in enumerate(lines) if line.startswith("[")]
    for pos, start in enumerate(headers):
        name = lines[start].strip()[1:-1]
        if name != "defaults" and normpath(name) == project:
            last = pos + 1 == len(headers)
            return start, None if last else headers[pos + 1]
    return None


def remove_project(project):
    path = config_path()
    with open(path) as f:
        lines = f.read().split("\n")
    found = find_section(lines, project)
    if found is None:
        return None

    start, end = found
    # The comments right above a section go with it.
    first = start
    while first > 0 and lines[first - 1].startswith("#"):
        first -= 1
    if end is None:
        end = len(lines)
    else:
        while lines[end - 1].startswith("#"):
            end -= 1

    text = "\n".join(lines[:first] + lines[end:])
    while "\n\n\n" in text:
        text = text.replace("\n\n\n", "\n\n")
    with open(path, "w") as f:
        f.write(text.strip("\n") + "\n" if text.strip() else "")
    return "\n".join(lines[first:end]).strip("\n") + "\n"


def conf_warnings(project, conf):
    builtin = resolve_paths(project, DEFAULT_RO)
    for path in builtin:
        if conf["ro"].count(path) > 1:
            yield f"ro = {tilde(path)} is built in, no need to list it"
    for mode in ("ro", "rw"):
        for path in dict.fromkeys(conf[mode]):
            if path not in builtin and not os.path.exists(path):
                yield f"{mode} = {tilde(path)} doesn't exist, it's skipped"
    for path in dict.fromkeys(conf["rw"]):
        if path in conf["ro"]:
            yield f"{tilde(path)} is both ro and rw, it's read-only"


# =====================================================================
# Stub
# =====================================================================


class UnknownStub(ValueError):
    pass


def parse_stub(path):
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
            "launcher": args[1],
            "script": args[pos - 1],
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
        stub = parse_stub(python)
    except ValueError:
        return "broken"
    if stub is None:
        return "NOT caged"
    # Written by a venvcage which is somewhere else, or an older one.
    return "caged" if stub_is(python, make_stub(stub["real"])) else "stale"


def write_stub(python, stub):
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


def stub_is(python, stub):
    try:
        with open(python, errors="replace") as f:
            return f.read() == stub and os.access(python, os.X_OK)
    except OSError:
        return False


def make_stub(real):
    python = os.path.realpath(sys.executable)
    script = os.path.abspath(launcher.__file__)
    return STUB.format(
        mark=STUB_MARK,
        python=shlex.quote(python),
        script=shlex.quote(script),
        real=shlex.quote(real),
    )


def stub_inode(project):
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


def stub_python(python):
    try:
        stub = parse_stub(python)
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
        real = stub_python(python)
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


def check_aliases(bin):
    for name in os.listdir(bin):
        path = os.path.join(bin, name)
        if not name.startswith("python") or name == "python":
            continue
        if not os.path.islink(path) or os.readlink(path) != "python":
            die(f"unsupported venv layout: {path} is not a symlink to python")


def check_visible(real, conf):
    visible = ["/usr", *conf["ro"], *conf["rw"]]
    if not any(real.startswith(path + "/") for path in visible):
        die(
            f"{real} won't be visible in the sandbox: add the directory of"
            " that Python to ro in the config"
        )


# =====================================================================
# Commands
# =====================================================================


def install(project):
    python = venv_python(project)
    bin = os.path.dirname(python)
    check_venv(project)
    config = load_config()
    listed = project_conf(config, project) is not None
    if not listed:
        config[project] = {}
    conf = project_conf(config, project)
    check_binds(project, conf)
    check_launcher(project, conf)
    # Installed already: write the stub again, this file may have moved.
    real = real_python(python)
    check_aliases(bin)
    check_visible(real, conf)

    stub = make_stub(real)
    stale = os.path.islink(python) or not stub_is(python, stub)
    if DRY_RUN:
        todo = stale or not listed
        print(f"{'would install' if todo else 'up to date'} in {project}")
        return

    if not listed:
        add_project(project)
    if stale:
        write_stub(python, stub)
    print(f"{color('installed', GREEN, sys.stdout)} in {project}")


def uninstall(project):
    python = venv_python(project)
    listed = project_conf(load_config(), project) is not None
    real = None
    # A listed project may have lost its venv, or its directory.
    if not listed or os.path.isdir(os.path.join(project, ".venv")):
        check_venv(project)
        real = stub_python(python)
    if real is None and not listed:
        die(f"not installed in {project}")

    if real is not None:
        os.unlink(python)
        os.symlink(real, python)
    print(f"{color('uninstalled', GREEN, sys.stdout)} from {project}")
    # Or venvcage sync would cage it again.
    section = remove_project(project) if listed else None
    if section and section.count("\n") > 1:
        print(f"removed from the config:\n{section}", end="")
    try:
        clean_home(project)
    except ValueError as err:
        die(err)


def show(project):
    conf = project_conf(load_config(), project)
    if conf is None:
        die(f"{project} is not listed in the config")

    print(color(f"[{tilde(project)}]", BOLD, sys.stdout))
    for key in CONFIG_LISTS:
        values = [tilde(value) for value in dict.fromkeys(conf[key])]
        sep = "\n" + " " * len(f"{key} = ")
        name = color(key, CYAN, sys.stdout)
        print(f"{name} = {sep.join(values)}".rstrip())
    for key in CONFIG_BOOLS:
        name = color(key, CYAN, sys.stdout)
        print(f"{name} = {str(conf[key]).lower()}")

    for msg in conf_warnings(project, conf):
        warn(msg)


def print_row(key, width, status):
    code = GREEN if status in {"caged", "ok", "updated"} else RED
    if status.startswith(("would", "stale")):
        code = YELLOW
    print(f"{key.ljust(width)}  {color(status, code, sys.stdout)}")


def list_projects():
    keys = [key for key in load_config() if key != "defaults"]
    width = max([len(key) for key in keys], default=0)
    for key in keys:
        print_row(key, width, venv_status(normpath(key)))


def last_error(ret):
    lines = ret.stderr.strip().splitlines()
    msg = lines[-1] if lines else f"exit status {ret.returncode}"
    return msg.removeprefix("venvcage: ")


def start_error(project):
    python = venv_python(project)
    stub = parse_stub(python)
    launcher, script, real = stub["launcher"], stub["script"], stub["real"]
    again = "run venvcage install again"
    if not os.path.exists(launcher):
        return f"the launcher's Python is gone ({tilde(launcher)}), {again}"
    if not os.path.exists(script):
        return f"venvcage's launcher is gone ({tilde(script)}), {again}"
    if not os.path.exists(real):
        return f"the venv's Python is gone ({tilde(real)}), recreate the venv"

    try:
        ret = subprocess.run(
            [python, "-c", "pass"],
            cwd=project,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as err:
        return str(err)
    if ret.returncode == 0:
        return None

    return last_error(ret)


def terminal_warning():
    try:
        with open("/proc/sys/dev/tty/legacy_tiocsti") as f:
            enabled = f.read().strip() != "0"
    except FileNotFoundError:
        # Kernels before 6.2 have no way to turn it off.
        return "this kernel lets a caged program type into your terminal"
    if enabled:
        return (
            "a caged program can type into your terminal, set"
            " dev.tty.legacy_tiocsti to 0"
        )
    return None


def check():
    config = load_config()
    keys = [key for key in config if key != "defaults"]
    width = max([len(key) for key in keys], default=0)
    failed = False
    msgs = []
    for key in keys:
        project = normpath(key)
        status = venv_status(project)
        if status in {"caged", "stale"}:
            error = start_error(project)
            if error:
                status = f"failed: {error}"
                failed = True
            elif status == "stale":
                status = "stale, run venvcage sync"
            else:
                status = "ok"
        print_row(key, width, status)
        conf = project_conf(config, project)
        msgs += [f"{key}: {msg}" for msg in conf_warnings(project, conf)]

    msg = terminal_warning()
    if msg:
        msgs.append(msg)
    for msg in msgs:
        warn(msg)
    if failed:
        sys.exit(1)


def sync():
    keys = [key for key in load_config() if key != "defaults"]
    width = max([len(key) for key in keys], default=0)
    # Not -m: it would import a venvcage from the current directory.
    parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = (
        f"import sys; sys.path.insert(0, {parent!r});"
        " from venvcage.cli import main; main()"
    )
    failed = False
    for key in keys:
        project = normpath(key)
        before = stub_inode(project)
        # In a process of its own: a project which can't be caged
        # must not stop the others.
        cmd = [sys.executable, "-I", "-c", code, "install", project]
        if DRY_RUN:
            cmd.append("--dry-run")
        ret = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if ret.returncode != 0:
            status = f"failed: {last_error(ret)}"
            failed = True
        elif DRY_RUN and ret.stdout.startswith("up to date"):
            status = "ok"
        elif DRY_RUN:
            status = "would cage" if before is None else "would update"
            failed = True
        elif before is None:
            status = "caged"
        elif stub_inode(project) != before:
            status = "updated"
        else:
            status = "ok"
        print_row(key, width, status)

    if failed:
        sys.exit(1)


def run_command(project, command):
    if not command:
        die("run: no command given")
    conf = sandbox_conf(project)
    if confined(conf):
        die("can't start the sandbox under this AppArmor profile")
    venv = os.path.join(project, ".venv")
    real = real_python(venv_python(project))
    check_visible(real, conf)

    # What activate does.
    env = filter_env(os.environ, conf["drop_env"], conf["keep_env"])
    env.pop("PYTHONHOME", None)
    env["VIRTUAL_ENV"] = venv
    env["PATH"] = f"{venv}/bin:{env.get('PATH', '/usr/bin:/bin')}"
    # Marks the prompt of bash, whatever its rc files set. Also, the
    # user's one may call a function which is not defined inside.
    env["PROMPT_COMMAND"] = 'PS1="(caged) ${PS1#(caged) }"'
    exec_bwrap(project, real, conf, env, command)


def clean_home(project):
    venv = os.path.join(project, ".venv")
    home = os.path.join(venv, "home")
    # No symlinks: they could lead out of the project.
    for path in (venv, home):
        if os.path.islink(path):
            msg = f"{path} is a symlink, not supported"
            raise ValueError(msg)
    if not os.path.isdir(home):
        return False

    try:
        shutil.rmtree(home)
    except OSError as err:
        msg = f"can't remove {err.filename}: {err.strerror}"
        raise ValueError(msg) from None
    print(f"removed {home}")
    return True


def clean(project):
    config = load_config()
    if ALL:
        projects = [normpath(key) for key in config if key != "defaults"]
    elif project_conf(config, project) is None:
        die(f"{project} is not listed in the config")
    else:
        projects = [project]

    failed = False
    for path in projects:
        try:
            removed = clean_home(path)
        except ValueError as err:
            error(err)
            failed = True
            continue
        if not removed and not ALL:
            print(f"nothing to clean in {path}")
    if failed:
        sys.exit(1)


def completion():
    if not INSTALL:
        print(COMPLETION, end="")
        return

    # Bash loads it from here the first time Tab is pressed.
    base = os.environ.get("XDG_DATA_HOME") or normpath("~/.local/share")
    path = os.path.join(base, "bash-completion", "completions", "venvcage")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(COMPLETION)
    print(f"wrote {path}")


# =====================================================================
# CLI
# =====================================================================


def find_project():
    cwd = path = os.getcwd()
    # Whatever it is: a broken .venv is refused later, not skipped.
    while not os.path.lexists(os.path.join(path, ".venv")):
        if path == os.path.dirname(path):
            die(f"no .venv in {cwd} or its parents")
        path = os.path.dirname(path)
    return path


def parse_cli():
    global COMMAND, PROJECT, INSTALL, DRY_RUN, ALL, RUN_CMD

    parser = argparse.ArgumentParser(
        prog="venvcage", description=venvcage.__doc__.split("\n")[0]
    )
    parser.add_argument(
        "--version", action="version", version=f"venvcage {__version__}"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    project_help = "default: the one around the current directory"
    dry_help = "say what would be done, change nothing"
    cmd = sub.add_parser(
        "install", help="put the launcher in <project>/.venv/bin/python"
    )
    cmd.add_argument("project", nargs="?", help=project_help)
    # For sync --dry-run.
    cmd.add_argument("--dry-run", action="store_true", help=argparse.SUPPRESS)
    cmd = sub.add_parser(
        "uninstall", help="put the plain interpreter back in <project>"
    )
    cmd.add_argument("project", nargs="?", help=project_help)
    cmd = sub.add_parser("sync", help="cage every project in the config")
    cmd.add_argument("--dry-run", action="store_true", help=dry_help)
    sub.add_parser("list", help="show the projects in the config")
    cmd = sub.add_parser(
        "show", help="print the settings <project> ends up with"
    )
    cmd.add_argument("project", nargs="?", help=project_help)
    sub.add_parser("check", help="start each caged venv, say what's wrong")
    cmd = sub.add_parser("clean", help="empty the sandbox's home of <project>")
    cmd.add_argument("project", nargs="?", help=project_help)
    cmd.add_argument(
        "--all", action="store_true", help="for every project in the config"
    )
    cmd = sub.add_parser("run", help="run a command in the sandbox")
    cmd.add_argument("--project", help=project_help)
    cmd.add_argument("cmd", nargs=argparse.REMAINDER, metavar="command ...")
    cmd = sub.add_parser("shell", help="same as: run bash")
    cmd.add_argument("--project", help=project_help)
    cmd = sub.add_parser("completion", help="print the shell completion")
    cmd.add_argument("shell", choices=["bash"])
    cmd.add_argument(
        "--install", action="store_true", help="write it where bash finds it"
    )
    args = parser.parse_args()
    COMMAND = args.command
    ALL = getattr(args, "all", False)
    if ALL and args.project is not None:
        die("give a project or --all, not both")
    if "project" in args and not ALL:
        PROJECT = find_project() if args.project is None else args.project
        PROJECT = os.path.abspath(normpath(PROJECT))
    INSTALL = getattr(args, "install", False)
    DRY_RUN = getattr(args, "dry_run", False)
    RUN_CMD = ["bash"] if COMMAND == "shell" else getattr(args, "cmd", [])
    if RUN_CMD[:1] == ["--"]:
        RUN_CMD = RUN_CMD[1:]


def main():
    parse_cli()
    if COMMAND == "list":
        list_projects()
    elif COMMAND == "completion":
        completion()
    elif COMMAND == "uninstall":
        uninstall(PROJECT)
    elif COMMAND == "show":
        show(PROJECT)
    elif COMMAND == "check":
        check()
    elif COMMAND == "sync":
        sync()
    elif COMMAND == "clean":
        clean(PROJECT)
    elif COMMAND in {"run", "shell"}:
        run_command(PROJECT, RUN_CMD)
    elif COMMAND == "install":
        install(PROJECT)
    else:
        die(f"{COMMAND}: not implemented")
