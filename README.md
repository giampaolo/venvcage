# venvcage

Transparent filesystem sandboxing for Python virtual environments on Linux.

A Python dependency runs as you. The day one of them turns malicious (a
hijacked release, a typosquat) it can read your SSH and GPG keys, your browser
cookies, your other repos. venvcage doesn't try to detect that. It runs the
project's virtualenv inside a [bubblewrap] sandbox, where the code can only
see the project directory.

## How it works

It replaces `.venv/bin/python` with a launcher. Every way of starting the
venv's Python goes through that file, so all of these are sandboxed, with no
command prefix and nothing to remember:

```console
pytest
python -m foo
uv run pytest
source .venv/bin/activate && python
make test
```

Inside the sandbox:

| Path                      | Access      |
| ------------------------- | ----------- |
| the project directory     | read-write  |
| its `.venv`               | read-only   |
| `/usr`, `/etc`            | read-only   |
| home                      | empty       |
| `/tmp`                    | private     |
| D-Bus, keyring, ssh-agent | not there   |
| other processes           | not visible |
| network                   | open        |

`.venv` is read-only because uv hard-links the installed packages to its
cache, which every other venv shares: a file changed in one venv would change
in all of them.

## Install

venvcage is not on PyPI yet. Install it from a checkout, as a tool:

```console
git clone https://github.com/giampaolo/venvcage.git
cd venvcage
make install
```

This installs venvcage as a uv tool, on the system Python. The `venvcage`
command ends up in `~/.local/bin`. It also installs the bash completion
(`venvcage completion bash --install`).

## Usage

Install the launcher into the project's venv:

```console
venvcage install ~/src/myproject
venvcage: installed in /home/me/src/myproject
```

This also adds the project to `~/.config/venvcage.toml`, creating the file
if it's missing:

```toml
[defaults]
ro = ["~/.cache/uv"]

["~/src/myproject"]
```

That's it:

```console
cd ~/src/myproject
python -c "open('/home/me/.ssh/id_rsa')"
FileNotFoundError: [Errno 2] No such file or directory: '/home/me/.ssh/id_rsa'
```

`venvcage list` shows the projects in that file, and whether their venv
still has the launcher:

```console
venvcage list
~/src/myproject     caged
~/src/otherproject  NOT caged
~/src/oldproject    missing
```

To undo, recreate the venv (`uv venv`).

## Exceptions

A project that needs more than its own directory says so in its table.
`[defaults]` applies to every project:

```toml
[defaults]
ro = ["~/.local/share/uv/python"]

["~/src/myproject"]
ro = ["~/src/otherproject"]
rw = ["~/.cache/myproject"]
```

`ro` paths are read-only, `rw` paths read-write. A path that doesn't exist is
skipped.

The file lives outside every project, so sandboxed code can't see it and
can't grant itself anything.

If the venv's interpreter isn't under `/usr` (a Python installed by uv, pyenv
and the like), its directory has to be listed, as above. `venvcage install`
tells you when it's missing.

### Host processes

The sandbox has its own PID namespace: `/proc` is there, but it lists only
the processes started inside. A project that has to see the others (a process
monitor, say) can ask to share the host's:

```toml
["~/src/myproject"]
host_pids = true
```

The code can then read the command line of every process and send signals to
yours. It still can't read their memory, environment or files.

### Programs confined by AppArmor

bubblewrap can't start from a program whose AppArmor profile forbids user
namespaces (an editor you confined yourself, for example). `confined_by` lists
the profiles under which venvcage skips the sandbox and starts the real
interpreter, since the profile is already doing the job:

```toml
[defaults]
confined_by = ["my-editor"]
```

There the code sees what that profile lets it see, which is usually more than
the project directory.

## What it doesn't protect from

- **The network is open.** Code in the sandbox can't read your keys, but it
  can send out what it does see: the project's source, its `.env`, the tokens
  in your environment variables.
- **Project files that run later, outside.** A dependency can still edit the
  `Makefile`, `setup.py` or a git hook, and those run unsandboxed the next
  time you use them.
- **Abstract sockets.** They belong to the network namespace, which is
  shared, so the X server (Xwayland included) stays reachable.
- **Installs.** `uv sync`, `uv pip install` and source builds run outside
  the sandbox.
- **A recreated venv.** `uv venv` puts the plain interpreter back, silently.
  `uv sync`, `uv lock`, `uv pip install` and `uv run` don't.

## Limitations

- Linux only.
- Only venvs laid out the way uv makes them (`bin/python` is a symlink to the
  interpreter). A venv made by `python -m venv` is refused.
- `pip install` from inside the venv fails, `.venv` is read-only. Install
  with uv, which runs outside.
- Python can't cache bytecode for the installed packages, unless
  `PYTHONPYCACHEPREFIX` is set.
- `.venv` must be a real directory, not a symlink.
- No host processes and no `/sys` inside, unless asked for (`host_pids`,
  `/sys` in `ro`).
- It can't start from a program that is itself confined in a way that
  forbids user namespaces (an editor under AppArmor, a container), unless the
  profile is listed in `confined_by`.

## Requirements

Python 3.11+ and [bubblewrap]. On Debian / Ubuntu:

```console
sudo apt install bubblewrap
```

## Similar projects

- [sandbox-venv]: the same idea in shell. It reads its options from a `.env`
  file inside the project.
- [drop], [senv], [hozo]: you enter a sandboxed shell or prefix the commands
  (`drop run pytest`). They also cover installs.

[bubblewrap]: https://github.com/containers/bubblewrap
[drop]: https://github.com/wrr/drop
[hozo]: https://pypi.org/project/hozo/
[sandbox-venv]: https://github.com/sandbox-utils/sandbox-venv
[senv]: https://pypi.org/project/h5i-senv/
