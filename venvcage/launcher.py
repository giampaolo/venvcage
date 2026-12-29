"""The launcher, which runs on every start of a caged Python.

`venvcage install <project>` replaces <project>/.venv/bin/python with
a stub. The stub runs this file with --run, which starts the real
interpreter in a sandbox that sees only the project.

Run as a script: it imports nothing from the package. The commands
are in cli.py.
"""

import configparser
import fnmatch
import os
import sys

CONFIG_LISTS = ("ro", "rw", "confined_by", "drop_env", "keep_env")
# With the value they have when the config doesn't set them.
CONFIG_BOOLS = {"host_pids": False, "persistent_home": True, "network": True}
# Applied to every project, before what the config says. The paths
# are fixed: the environment can be set from files in the project.
DEFAULT_RO = ("~/.cache/uv", "~/.local/share/uv/python", ".git")
# Where the base stubs are, in a directory named after the project.
# Not in .venv: uv lets a wheel write any file there.
BASE_ROOT = "~/.local/share/venvcage"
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
# Not from PATH: .venv/bin comes first there.
BWRAP = ("/usr/bin/bwrap", "/bin/bwrap")

CONFIG_FILE = None
PROJECT = None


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


def normpath(path):
    return os.path.normpath(os.path.expanduser(path))


# =====================================================================
# Config
# =====================================================================


def config_path():
    if CONFIG_FILE is not None:
        return CONFIG_FILE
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
        with open(path, encoding="utf-8") as f:
            parser.read_file(f)
    except FileNotFoundError:
        return {}
    except OSError as err:
        return die(f"{path}: {err.strerror}")
    except UnicodeError:
        return die(f"{path} is not valid UTF-8")
    except configparser.Error as err:
        return die(f"{path}: {config_error(err)}")

    config = {}
    for name in parser.sections():
        # Or it'd depend on the current directory.
        if name != "defaults" and not os.path.isabs(normpath(name)):
            return die(
                f"{path}: [{name}] must be an absolute path, or start with ~"
            )
        table = config[name] = {}
        for key, value in parser[name].items():
            if key in CONFIG_LISTS:
                lines = [line.strip() for line in value.splitlines()]
                table[key] = [line for line in lines if line]
            elif key in CONFIG_BOOLS:
                try:
                    table[key] = parser[name].getboolean(key)
                except ValueError:
                    return die(
                        f"{path}: {key} in [{name}] must be true or false"
                    )
            else:
                return die(f"{path}: unknown key {key!r} in [{name}]")
        if "unconfined" in table.get("confined_by", []):
            return die(
                f"{path}: confined_by = unconfined in [{name}] would turn"
                " the sandbox off"
            )
    return config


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


def base_dir(project):
    return normpath(BASE_ROOT) + project + "/base"


def base_python(project, real):
    return os.path.join(base_dir(project), "bin", os.path.basename(real))


def stdlib_zips(project, real):
    # Python looks for its stdlib as a zip first, from the base
    # directory up to /. An empty one there stops it at once.
    name = os.path.basename(real)
    base = base_dir(project)
    fname = name.replace(".", "", 1) + ".zip"
    return [
        os.path.join(base, x, fname)
        for x in ("lib", "lib64")
        if os.path.isdir(os.path.join(base, x, name))
    ]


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
    # Make it read-only. The tmpfs above was writable, which bwrap
    # needed to fill it.
    args += ["--remount-ro", bin]
    return args


def bwrap_args(project, real, conf, home, cwd, pycache):
    # bwrap starts from an empty filesystem: a path exists in the
    # sandbox only if an option puts it there. Options apply in order,
    # so a later one can cover part of an earlier one.
    venv = os.path.join(project, ".venv")

    # Make a host directory appear in the sandbox, read-only. First
    # the path on the host, then the one inside.
    args = ["--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc"]

    # Create a symlink inside. On most distros /bin, /lib etc. are
    # symlinks into /usr.
    for path in ("/bin", "/sbin", "/lib", "/lib64"):
        if os.path.islink(path):
            args += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            args += ["--ro-bind", path, path]

    # Same as --ro-bind, but skipped if the path is missing.
    # /etc/resolv.conf (DNS) is often a symlink into this directory.
    resolve = "/run/systemd/resolve"
    args += ["--ro-bind-try", resolve, resolve]

    if not conf["host_pids"]:
        # New PID namespace. The code sees only the processes started
        # in the sandbox.
        args.append("--unshare-pid")

    # New user namespace. The code still runs as our user, but it
    # can't read the memory or the environment of the processes
    # outside, which host_pids lets it see. It can still send them
    # signals. bwrap does this by default, unless it's installed
    # setuid.
    args.append("--unshare-user")

    # New IPC namespace. System V shared memory, semaphores and
    # message queues of the host are out of reach.
    args.append("--unshare-ipc")

    if not conf["network"]:
        # New network namespace, with the loopback interface only.
        # Nothing outside can be reached: the internet, what listens
        # on 127.0.0.1 on the host, abstract sockets (the X server).
        args.append("--unshare-net")

    # Mount a new /proc. It lists the processes of the PID
    # namespace we are in.
    args += ["--proc", "/proc"]

    # Mount a new /dev, with the basic devices only (null, zero,
    # urandom, tty and a few more).
    args += ["--dev", "/dev"]

    # Mount an empty filesystem. It lives in memory and is gone
    # when the sandbox exits.
    args += ["--tmpfs", "/tmp"]

    persistent = conf["persistent_home"]
    if persistent:
        # Same as --ro-bind, but writable. The home is a directory
        # of the venv, and lasts as long as the venv.
        venv_home = os.path.join(venv, "home")
        os.makedirs(venv_home, exist_ok=True)
        args += ["--bind", venv_home, home]
    else:
        # An empty home, lost when the sandbox exits.
        args += ["--tmpfs", home]

    # The project is writable, but .venv inside it is not: the code
    # can't change the launcher or the installed packages.
    args += ["--bind", project, project]
    args += ["--ro-bind", venv, venv]

    # When caged, bin/python points to the base stub, which the
    # real interpreter is mounted over below: Python names that path
    # as its base interpreter. Outside, it's a stub of ours, so an
    # environment built on it (uv run --with) starts in the sandbox.
    base = base_python(project, real)
    caged = os.path.isfile(base)
    args += venv_bin_args(os.path.join(venv, "bin"), base if caged else real)
    binds = [("--ro-bind", "/usr"), ("--bind", project)]

    paths = [(path, "--bind") for path in conf["rw"]]
    paths += [(path, "--ro-bind") for path in conf["ro"]]
    # Parents first, or they'd cover the paths inside them.
    for path, flag in sorted(dict.fromkeys(paths), key=lambda item: item[0]):
        if os.path.exists(path):
            args += [flag, os.path.realpath(path), path]
            binds.append((flag, path))

    if caged:
        # After the paths above, so none of them covers it. A file
        # can be mounted over a file.
        path = base_dir(project)
        args += ["--ro-bind", path, path, "--ro-bind", real, base]
        binds.append(("--ro-bind", path))

    if pycache:
        # PYTHONPYCACHEPREFIX is set: Python keeps the .pyc files in
        # that directory, in a subtree for each source path. Bind the
        # subtree of every path bound above, writable only if the
        # path is. The missing ones are skipped.
        os.makedirs(pycache + project, exist_ok=True)
        for flag, path in binds:
            args += [flag + "-try", pycache + path, pycache + path]
    elif persistent:
        # Set an environment variable inside. .venv is read-only,
        # Python can't save .pyc files there.
        pycache = home + "/.cache/pycache"
        args += ["--setenv", "PYTHONPYCACHEPREFIX", pycache]

    inside = cwd == project or cwd.startswith(project + "/")
    # Kill what runs in the sandbox if bwrap dies, or the process
    # which started it.
    args.append("--die-with-parent")
    # The directory Python starts in. Ours, if it's in the project.
    args += ["--chdir", cwd if inside else project]
    # End of bwrap's options. What follows is the command to run.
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
        return die(f"no .venv in {project}")

    # A symlink sits in the writable project: sandboxed code could
    # point it somewhere else.
    for path in (".venv", ".venv/bin", ".venv/home"):
        path = os.path.join(project, path)
        if os.path.islink(path):
            return die(f"{path} is a symlink, not supported")


def check_binds(project, conf):
    # A bind on top of .venv would hide the read-only one.
    venv = os.path.realpath(os.path.join(project, ".venv"))
    for mode in ("ro", "rw"):
        for path in conf[mode]:
            real = os.path.realpath(path)
            if os.path.commonpath([real, venv]) in {real, venv}:
                return die(f"{mode} = {path} in the config covers {venv}")
            # Sandboxed code can make symlinks in the project.
            inside = path.startswith(project + "/")
            if (
                inside
                and real != os.path.realpath(project) + path[len(project) :]
            ):
                return die(
                    f"{mode} = {path} in the config goes through a symlink"
                )


def check_own_files(project, conf):
    # The package and the base stub run outside the sandbox. The
    # config says what the sandbox can see.
    for file in (os.path.dirname(__file__), config_path(), base_dir(project)):
        file = os.path.realpath(file)
        for path in (project, *conf["rw"]):
            real = os.path.realpath(path)
            if os.path.commonpath([file, real]) in {file, real}:
                return die(f"{file} would be writable in the sandbox")


def sandbox_conf(project):
    check_venv(project)
    conf = project_conf(load_config(), project)
    if conf is None:
        return die(f"{project} is not listed in the config")
    check_binds(project, conf)
    check_own_files(project, conf)
    return conf


def check_stdlib_zips(project, real):
    zips = stdlib_zips(project, real)
    if not zips:
        return die(f"can't find the standard library of {real}")
    for path in zips:
        if not os.path.isfile(path):
            return die(f"{path} is missing, run venvcage sync")


def confined(conf):
    # bwrap can't start under these profiles.
    confined_by = conf["confined_by"]
    return confined_by and set(confined_by) & set(apparmor_profiles())


def find_bwrap():
    for path in BWRAP:
        if os.access(path, os.X_OK):
            return path
    return die("bwrap not found or not executable, install bubblewrap")


def exec_bwrap(project, real, conf, env, cmd):
    home = normpath("~")
    pycache = env.get("PYTHONPYCACHEPREFIX")
    args = bwrap_args(project, real, conf, home, os.getcwd(), pycache)
    os.execve(find_bwrap(), ["bwrap", *args, *cmd], env)


# =====================================================================
# Launcher (--run)
# =====================================================================


def run(argv):
    real, argv0, *rest = argv
    argv0 = os.path.abspath(argv0)
    project = PROJECT
    if project is None:
        project = os.path.dirname(os.path.dirname(os.path.dirname(argv0)))
    conf = sandbox_conf(project)
    base = base_python(project, real)
    if not os.path.isfile(base):
        return die(f"{base} is missing, run venvcage sync")

    env = filter_env(os.environ, conf["drop_env"], conf["keep_env"])
    # uv builds a package in an environment made on the base stub.
    # The build has to write in uv's cache, so it runs outside, as
    # it would without venvcage.
    build = PROJECT is not None and "UV_INTERNAL__BUILD_DIR" in os.environ
    if build:
        env = os.environ
    if build or confined(conf):
        # Outside, what is made on the base stub needs our zip.
        if PROJECT is not None:
            check_stdlib_zips(project, real)
        os.execve(real, [argv0, *rest], env)
    exec_bwrap(project, real, conf, env, [argv0, *rest])


def main():
    global CONFIG_FILE, PROJECT

    argv = sys.argv[1:]
    if argv[:1] == ["--config"]:
        CONFIG_FILE = argv[1]
        argv = argv[2:]
    # From the base stub, which other environments start.
    if argv[:1] == ["--project"]:
        PROJECT = argv[1]
        argv = argv[2:]
    if argv[:1] != ["--run"]:
        return die("this is the launcher, use the venvcage command")
    run(argv[1:])


if __name__ == "__main__":
    main()
