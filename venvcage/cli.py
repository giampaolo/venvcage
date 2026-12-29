"""The venvcage commands: install, uninstall, sync, list, show, check,
clean, run, shell, completion.

What the venvcage command runs. The launcher in .venv/bin/python
doesn't load this file.
"""

import argparse
import os
import shutil
import subprocess
import sys

import venvcage
from venvcage import __version__
from venvcage import stub
from venvcage.launcher import BOLD
from venvcage.launcher import CONFIG_BOOLS
from venvcage.launcher import CONFIG_LISTS
from venvcage.launcher import CYAN
from venvcage.launcher import DEFAULT_RO
from venvcage.launcher import GREEN
from venvcage.launcher import RED
from venvcage.launcher import YELLOW
from venvcage.launcher import check_binds
from venvcage.launcher import check_own_files
from venvcage.launcher import check_venv
from venvcage.launcher import color
from venvcage.launcher import config_path
from venvcage.launcher import confined
from venvcage.launcher import die
from venvcage.launcher import error
from venvcage.launcher import exec_bwrap
from venvcage.launcher import filter_env
from venvcage.launcher import find_bwrap
from venvcage.launcher import load_config
from venvcage.launcher import normpath
from venvcage.launcher import project_conf
from venvcage.launcher import resolve_paths
from venvcage.launcher import sandbox_conf

COMPLETION = os.path.join(os.path.dirname(__file__), "completion.bash")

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
    with open(path, "a+", encoding="utf-8") as f:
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
    with open(path, encoding="utf-8") as f:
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
    with open(path, "w", encoding="utf-8") as f:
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
# Checks
# =====================================================================


def check_aliases(bin):
    for name in os.listdir(bin):
        path = os.path.join(bin, name)
        if not name.startswith("python") or name == "python":
            continue
        if not os.path.islink(path) or os.readlink(path) != "python":
            return die(
                f"unsupported venv layout: {path} is not a symlink to python"
            )


def check_name(project):
    # The path becomes a section header in the config.
    if "\n" in project or "\r" in project:
        return die(f"{project!r} has a line break in its name")


def check_visible(real, conf):
    visible = ["/usr", *conf["ro"], *conf["rw"]]
    if not any(real.startswith(path + "/") for path in visible):
        return die(
            f"{real} won't be visible in the sandbox: add the directory of"
            " that Python to ro in the config"
        )


# =====================================================================
# Commands
# =====================================================================


def install(project):
    python = stub.venv_python(project)
    bin = os.path.dirname(python)
    find_bwrap()
    check_name(project)
    check_venv(project)
    config = load_config()
    listed = project_conf(config, project) is not None
    if not listed:
        config[project] = {}
    conf = project_conf(config, project)
    check_binds(project, conf)
    check_own_files(project, conf)
    # Installed already: write the stub again, this file may have moved.
    real = stub.real_python(python)
    check_aliases(bin)
    check_visible(real, conf)

    text = stub.make(real)
    stale = (
        os.path.islink(python)
        or not stub.matches(python, text)
        or not stub.base_matches(project, real)
    )
    if DRY_RUN:
        todo = stale or not listed
        print(f"{'would install' if todo else 'up to date'} in {project}")
        return

    if not listed:
        add_project(project)
    if stale:
        with stub.locked(project):
            stub.write_base(project, real)
            stub.write(python, text)
    print(f"{color('installed', GREEN, sys.stdout)} in {project}")


def uninstall(project):
    python = stub.venv_python(project)
    listed = project_conf(load_config(), project) is not None
    real = None
    # A listed project may have lost its venv, or its directory.
    if not listed or os.path.isdir(os.path.join(project, ".venv")):
        check_venv(project)
        real = stub.recorded_python(python)
    if real is None and not listed:
        return die(f"not installed in {project}")

    if real is not None:
        os.unlink(python)
        os.symlink(real, python)
    stub.remove_base(project)
    print(f"{color('uninstalled', GREEN, sys.stdout)} from {project}")
    # Or venvcage sync would cage it again.
    section = remove_project(project) if listed else None
    if section and section.count("\n") > 1:
        print(f"removed from the config:\n{section}", end="")
    try:
        clean_home(project)
    except ValueError as err:
        return die(err)


def show(project):
    conf = project_conf(load_config(), project)
    if conf is None:
        return die(f"{project} is not listed in the config")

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
        print_row(key, width, stub.venv_status(normpath(key)))


def last_error(ret):
    lines = ret.stderr.strip().splitlines()
    msg = lines[-1] if lines else f"exit status {ret.returncode}"
    return msg.removeprefix("venvcage: ")


def start_error(project):
    python = stub.venv_python(project)
    info = stub.parse(python)
    again = "run venvcage install again"
    path = info["python"]
    if not os.path.exists(path):
        return f"the launcher's Python is gone ({tilde(path)}), {again}"
    path = info["launcher"]
    if not os.path.exists(path):
        return f"venvcage's launcher is gone ({tilde(path)}), {again}"
    path = info["real"]
    if not os.path.exists(path):
        return f"the venv's Python is gone ({tilde(path)}), recreate the venv"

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
        status = stub.venv_status(project)
        if status in {"caged", "stale"}:
            error = start_error(project)
            if error:
                status = f"failed: {error}"
                failed = True
            elif status == "stale":
                status = "stale, run venvcage sync"
            else:
                status = "ok"
        else:
            failed = True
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
        before = stub.inode(project)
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
        elif stub.inode(project) != before:
            status = "updated"
        else:
            status = "ok"
        print_row(key, width, status)

    if not DRY_RUN:
        # What a project deleted without an uninstall leaves behind.
        projects = [normpath(key) for key in keys]
        for project in stub.base_projects():
            venv = os.path.join(project, ".venv")
            if project not in projects or not os.path.isdir(venv):
                stub.remove_base(project)

    if failed:
        sys.exit(1)


def run_command(project, command):
    if not command:
        return die("run: no command given")
    conf = sandbox_conf(project)
    if confined(conf):
        return die("can't start the sandbox under this AppArmor profile")
    venv = os.path.join(project, ".venv")
    real = stub.real_python(stub.venv_python(project))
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
        return die(f"{project} is not listed in the config")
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
    with open(COMPLETION) as f:
        script = f.read()
    if not INSTALL:
        print(script, end="")
        return

    # Bash loads it from here the first time Tab is pressed.
    base = os.environ.get("XDG_DATA_HOME") or normpath("~/.local/share")
    path = os.path.join(base, "bash-completion", "completions", "venvcage")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(script)
    print(f"wrote {path}")


# =====================================================================
# CLI
# =====================================================================


def find_project():
    cwd = path = os.getcwd()
    # Whatever it is: a broken .venv is refused later, not skipped.
    while not os.path.lexists(os.path.join(path, ".venv")):
        if path == os.path.dirname(path):
            return die(f"no .venv in {cwd} or its parents")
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
        return die("give a project or --all, not both")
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
        return die(f"{COMMAND}: not implemented")
