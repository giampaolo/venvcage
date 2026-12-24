<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/_static/logo-dark.svg">
    <img src="docs/_static/logo.svg" alt="venvcage" width="140">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/giampaolo/venvcage/actions/workflows/tests.yml"><img src="https://github.com/giampaolo/venvcage/actions/workflows/tests.yml/badge.svg?branch=master" alt="tests"></a>
</p>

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

```bash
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
| home                      | its own     |
| `/tmp`                    | private     |
| D-Bus, keyring, ssh-agent | not there   |
| other processes           | not visible |
| network                   | open        |

## Install

Linux only. It needs Python 3.11+ and [bubblewrap]
(`sudo apt install bubblewrap`). venvcage is not on PyPI yet, install it from
a checkout:

```bash
git clone https://github.com/giampaolo/venvcage.git
cd venvcage
make install
```

## Usage

Install the launcher into the project's venv:

```console
$ venvcage install ~/src/myproject
installed in /home/me/src/myproject
```

That's it:

```console
$ cd ~/src/myproject
$ python -c "open('/home/me/.ssh/id_rsa')"
FileNotFoundError: [Errno 2] No such file or directory: '/home/me/.ssh/id_rsa'
```

A project that needs more than its own directory says so in
`~/.config/venvcage.conf`:

```ini
[~/src/myproject]
ro = ~/src/otherproject
rw = ~/.cache/myproject
```

## What it doesn't protect from

The network is open, so code in the sandbox can still send out what it sees:
the project's source, its `.env`, most of your environment variables.
Installs (`uv sync`, `uv pip install`) run outside the sandbox. Only venvs
made by uv are supported.

## Documentation

In [docs/](docs/):

- [Install](docs/install.rst)
- [Commands](docs/commands.rst)
- [Configuration](docs/configuration.rst)
- [Recipes](docs/recipes.rst)
- [Security model](docs/security.rst)
- [Similar projects](docs/alternatives.rst)

[bubblewrap]: https://github.com/containers/bubblewrap
