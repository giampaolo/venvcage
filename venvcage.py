"""Run a project's virtualenv inside a bubblewrap sandbox.

`venvcage install <project>` replaces <project>/.venv/bin/python with
a stub. The stub runs this file with --run, which starts the real
interpreter in a sandbox that sees only the project.
"""

import configparser
import fnmatch
import os
import shlex
import sys

__version__ = "0.0.1"

STUB_MARK = "# venvcage"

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

CONFIG_LISTS = ("ro", "rw", "confined_by", "drop_env", "keep_env")
# With the value they have when the config doesn't set them.
CONFIG_BOOLS = {"host_pids": False, "persistent_home": True}
# Applied to every project, before what the config says. The paths
# are fixed: the environment can be set from files in the project.
DEFAULT_RO = ("~/.cache/uv", "~/.local/share/uv/python", ".git")
DEFAULT_DROP_ENV = (
    "*TOKEN*",
    "*SECRET*",
    "*PASSWORD*",
    "*PASSWD*",
    "*CREDENTIAL*",
    "*KEY*",
)
BOLD = "1"
RED = "31"
GREEN = "32"
YELLOW = "33"
CYAN = "36"

COMMAND = None
PROJECT = None
INSTALL = False
DRY_RUN = False
ALL = False
RUN_CMD = []


# =====================================================================
# Utils
# =====================================================================


def color(text, code, file):
    if not file.isatty() or os.environ.get("NO_COLOR"):
        return text
    return f"\033[{code}m{text}\033[0m"


def error(msg):
    prefix = color("venvcage:", RED, sys.stderr)
    print(f"{prefix} {msg}", file=sys.stderr)


def die(msg):
    error(msg)
    sys.exit(1)


def warn(msg):
    prefix = color("warning:", YELLOW, sys.stderr)
    print(f"{prefix} {msg}", file=sys.stderr)


def normpath(path):
    return os.path.normpath(os.path.expanduser(path))


def tilde(path):
    home = normpath("~")
    if path.startswith(home + "/"):
        path = "~" + path[len(home) :]
    return path


# =====================================================================
# Config
# =====================================================================


def config_path():
    base = os.environ.get("XDG_CONFIG_HOME") or normpath("~/.config")
    return os.path.join(base, "venvcage.conf")


def config_error(err):
    if isinstance(err, configparser.MissingSectionHeaderError):
        return f"line {err.lineno}: no [section] before it"
    if isinstance(err, configparser.ParsingError):
        lineno, line = err.errors[0]
        if line[:1] in {"'", '"'}:
            # Older Pythons give the repr() of the line.
            import ast

            try:
                line = ast.literal_eval(line)
            except (ValueError, SyntaxError):
                # Not a repr(), just a line starting with a quote.
                pass
        return f"line {lineno}: can't parse {line.strip()!r}"
    if isinstance(err, configparser.DuplicateSectionError):
        return f"line {err.lineno}: [{err.section}] is there twice"
    if isinstance(err, configparser.DuplicateOptionError):
        return (
            f"line {err.lineno}: {err.option} is there twice in"
            f" [{err.section}]"
        )
    return err.message


def load_config():
    path = config_path()
    parser = configparser.ConfigParser(
        delimiters=("=",),
        comment_prefixes=("#",),
        interpolation=None,
        # No section that applies to all the others, [defaults] is ours.
        default_section="",
    )
    parser.optionxform = str
    try:
        with open(path) as f:
            parser.read_file(f)
    except FileNotFoundError:
        return {}
    except OSError as err:
        die(f"{path}: {err.strerror}")
    except configparser.Error as err:
        die(f"{path}: {config_error(err)}")

    config = {}
    for name in parser.sections():
        # Or it'd depend on the current directory.
        if name != "defaults" and not os.path.isabs(normpath(name)):
            die(f"{path}: [{name}] must be an absolute path, or start with ~")
        table = config[name] = {}
        for key, value in parser[name].items():
            if key in CONFIG_LISTS:
                lines = [line.strip() for line in value.splitlines()]
                table[key] = [line for line in lines if line]
            elif key in CONFIG_BOOLS:
                try:
                    table[key] = parser[name].getboolean(key)
                except ValueError:
                    die(f"{path}: {key} in [{name}] must be true or false")
            else:
                die(f"{path}: unknown key {key!r} in [{name}]")
    return config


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


def resolve_paths(project, paths):
    # A relative path is inside the project.
    paths = [os.path.join(project, os.path.expanduser(p)) for p in paths]
    return [normpath(p) for p in paths]


def project_conf(config, project):
    table = None
    for key in config:
        if key != "defaults" and normpath(key) == project:
            table = config[key]
    if table is None:
        return None

    defaults = config.get("defaults", {})
    conf = {}
    for mode in ("ro", "rw"):
        paths = defaults.get(mode, []) + table.get(mode, [])
        conf[mode] = resolve_paths(project, paths)
    # Listing a built-in path as rw makes it writable.
    builtin = resolve_paths(project, DEFAULT_RO)
    conf["ro"] = [p for p in builtin if p not in conf["rw"]] + conf["ro"]
    for key in ("confined_by", "drop_env", "keep_env"):
        conf[key] = defaults.get(key, []) + table.get(key, [])
    conf["drop_env"] = [*DEFAULT_DROP_ENV, *conf["drop_env"]]
    for key, value in CONFIG_BOOLS.items():
        conf[key] = table.get(key, defaults.get(key, value))
    return conf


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
# Sandbox
# =====================================================================


def parse_apparmor_label(label):
    # E.g. "foo (enforce)", or "foo//&bar (enforce)" when stacked.
    names, _, mode = label.partition(" (")
    if mode not in {"", "enforce)", "kill)"}:
        # In complain mode the profile blocks nothing.
        return []
    return names.split("//&")


def apparmor_profiles():
    try:
        with open("/proc/self/attr/apparmor/current") as f:
            return parse_apparmor_label(f.read().strip())
    except FileNotFoundError:
        # No AppArmor.
        return []


def venv_bin_args(bin, real):
    # Rebuild bin as it was before install: python is a symlink to the
    # real interpreter again. Some Pythons can't find their stdlib when
    # they are a copy.
    args = ["--tmpfs", bin]
    for name in sorted(os.listdir(bin)):
        path = os.path.join(bin, name)
        if name == "python":
            args += ["--symlink", real, path]
        elif os.path.islink(path):
            args += ["--symlink", os.readlink(path), path]
        else:
            args += ["--ro-bind", path, path]
    args += ["--remount-ro", bin]
    return args


def bwrap_args(project, real, conf, home, cwd, pycache):
    venv = os.path.join(project, ".venv")
    args = ["--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc"]
    for path in ("/bin", "/sbin", "/lib", "/lib64"):
        if os.path.islink(path):
            args += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            args += ["--ro-bind", path, path]
    resolve = "/run/systemd/resolve"
    args += ["--ro-bind-try", resolve, resolve]
    if not conf["host_pids"]:
        args.append("--unshare-pid")
    args += ["--unshare-ipc", "--proc", "/proc"]
    args += ["--dev", "/dev", "--tmpfs", "/tmp"]
    persistent = conf["persistent_home"]
    if persistent:
        # A home of its own, which lasts as long as the venv.
        venv_home = os.path.join(venv, "home")
        os.makedirs(venv_home, exist_ok=True)
        args += ["--bind", venv_home, home]
    else:
        args += ["--tmpfs", home]

    args += ["--bind", project, project]
    args += ["--ro-bind", venv, venv]
    args += venv_bin_args(os.path.join(venv, "bin"), real)
    binds = [("--ro-bind", "/usr"), ("--bind", project)]
    paths = [(path, "--bind") for path in conf["rw"]]
    paths += [(path, "--ro-bind") for path in conf["ro"]]
    # Parents first, or they'd cover the paths inside them.
    for path, flag in sorted(dict.fromkeys(paths), key=lambda item: item[0]):
        if os.path.exists(path):
            args += [flag, os.path.realpath(path), path]
            binds.append((flag, path))

    if pycache:
        os.makedirs(pycache + project, exist_ok=True)
        for flag, path in binds:
            args += [flag + "-try", pycache + path, pycache + path]
    elif persistent:
        # .venv is read-only, Python can't save .pyc files there.
        pycache = home + "/.cache/pycache"
        args += ["--setenv", "PYTHONPYCACHEPREFIX", pycache]

    inside = cwd == project or cwd.startswith(project + "/")
    args += ["--die-with-parent", "--chdir", cwd if inside else project]
    args.append("--")
    return args


def env_matches(name, patterns):
    return any(
        fnmatch.fnmatchcase(name.upper(), pat.upper()) for pat in patterns
    )


def filter_env(environ, drop, keep):
    env = {}
    for name, value in environ.items():
        if not env_matches(name, drop) or env_matches(name, keep):
            env[name] = value
    return env


def check_venv(project):
    if not os.path.isdir(os.path.join(project, ".venv")):
        die(f"no .venv in {project}")

    # A symlink sits in the writable project: sandboxed code could
    # point it somewhere else.
    for path in (".venv", ".venv/bin", ".venv/home"):
        path = os.path.join(project, path)
        if os.path.islink(path):
            die(f"{path} is a symlink, not supported")


def check_binds(project, conf):
    # A bind on top of .venv would hide the read-only one.
    venv = os.path.realpath(os.path.join(project, ".venv"))
    for mode in ("ro", "rw"):
        for path in conf[mode]:
            real = os.path.realpath(path)
            if os.path.commonpath([real, venv]) in {real, venv}:
                die(f"{mode} = {path} in the config covers {venv}")
            # Sandboxed code can make symlinks in the project.
            inside = path.startswith(project + "/")
            if (
                inside
                and real != os.path.realpath(project) + path[len(project) :]
            ):
                die(f"{mode} = {path} in the config goes through a symlink")


def check_visible(real, conf):
    visible = ["/usr", *conf["ro"], *conf["rw"]]
    if not any(real.startswith(path + "/") for path in visible):
        die(
            f"{real} won't be visible in the sandbox: add the directory of"
            " that Python to ro in the config"
        )


def check_launcher(project, conf):
    # This file runs outside the sandbox, on every start. The config
    # says what the sandbox can see.
    for file in (__file__, config_path()):
        file = os.path.realpath(file)
        for path in (project, *conf["rw"]):
            if file.startswith(os.path.realpath(path) + "/"):
                die(f"{file} would be writable in the sandbox")


# =====================================================================
# Launcher (--run)
# =====================================================================


def sandbox_conf(project):
    check_venv(project)
    conf = project_conf(load_config(), project)
    if conf is None:
        die(f"{project} is not listed in the config")
    check_binds(project, conf)
    check_launcher(project, conf)
    return conf


def confined(conf):
    # bwrap can't start under these profiles.
    confined_by = conf["confined_by"]
    return confined_by and set(confined_by) & set(apparmor_profiles())


def exec_bwrap(project, real, conf, env, cmd):
    home = normpath("~")
    pycache = env.get("PYTHONPYCACHEPREFIX")
    args = bwrap_args(project, real, conf, home, os.getcwd(), pycache)
    # Not from PATH: .venv/bin comes first there.
    for bwrap in ("/usr/bin/bwrap", "/bin/bwrap"):
        if os.path.exists(bwrap):
            os.execve(bwrap, ["bwrap", *args, *cmd], env)
    die("bwrap not found, install bubblewrap")


def run(argv):
    real, argv0, *rest = argv
    argv0 = os.path.abspath(argv0)
    project = os.path.dirname(os.path.dirname(os.path.dirname(argv0)))
    conf = sandbox_conf(project)

    env = filter_env(os.environ, conf["drop_env"], conf["keep_env"])
    if confined(conf):
        os.execve(real, [argv0, *rest], env)
    exec_bwrap(project, real, conf, env, [argv0, *rest])


# =====================================================================
# Stub
# =====================================================================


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
        args = shlex.split(lines[2])
        pos = args.index("--run")
        return {
            "launcher": args[1],
            "script": args[pos - 1],
            "real": args[pos + 1],
        }
    except (ValueError, IndexError):
        msg = f"can't read the interpreter from {path}"
        raise ValueError(msg) from None


def venv_python(project):
    return os.path.join(project, ".venv", "bin", "python")


def venv_status(project):
    if not os.path.isdir(project):
        return "missing"
    try:
        caged = parse_stub(venv_python(project)) is not None
    except ValueError:
        return "broken"
    return "caged" if caged else "NOT caged"


def write_stub(python, stub):
    # Not needed by --run.
    import tempfile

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


def stub_inode(project):
    if venv_status(project) != "caged":
        return None
    try:
        return os.stat(venv_python(project)).st_ino
    except OSError:
        return None


def real_python(python):
    # Twice: another install may turn the symlink into the launcher
    # between the two checks.
    for _ in range(2):
        try:
            stub = parse_stub(python)
        except ValueError as err:
            die(f"{err}, recreate the venv")
        if stub is not None:
            return stub["real"]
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

    cmd = [
        os.path.realpath(sys.executable),
        "-I",
        "-S",
        os.path.abspath(__file__),
        "--run",
        real,
    ]
    stub = f'#!/bin/sh\n{STUB_MARK}\nexec {shlex.join(cmd)} "$0" "$@"\n'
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
    stub = None
    # A listed project may have lost its venv, or its directory.
    if not listed or os.path.isdir(os.path.join(project, ".venv")):
        check_venv(project)
        try:
            stub = parse_stub(python)
        except ValueError as err:
            die(f"{err}, recreate the venv")
    if stub is None and not listed:
        die(f"not installed in {project}")

    if stub is not None:
        os.unlink(python)
        os.symlink(stub["real"], python)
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
    if status.startswith("would"):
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
    # Not needed by --run.
    import subprocess

    python = venv_python(project)
    stub = parse_stub(python)
    launcher, script, real = stub["launcher"], stub["script"], stub["real"]
    again = "run venvcage install again"
    if not os.path.exists(launcher):
        return f"the launcher's Python is gone ({tilde(launcher)}), {again}"
    if not os.path.exists(script):
        return f"venvcage.py is gone ({tilde(script)}), {again}"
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
        if status == "caged":
            error = start_error(project)
            status = f"failed: {error}" if error else "ok"
            failed = failed or bool(error)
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
    # Not needed by --run.
    import subprocess

    keys = [key for key in load_config() if key != "defaults"]
    width = max([len(key) for key in keys], default=0)
    failed = False
    for key in keys:
        project = normpath(key)
        before = stub_inode(project)
        # In a process of its own: a project which can't be caged
        # must not stop the others.
        cmd = [sys.executable, os.path.abspath(__file__), "install", project]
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
    # Not needed by --run.
    import shutil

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

    import argparse

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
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
    if sys.argv[1:2] == ["--run"]:
        run(sys.argv[2:])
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


if __name__ == "__main__":
    main()
