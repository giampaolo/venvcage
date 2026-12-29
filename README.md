<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/_static/logo-dark.svg">
    <img src="docs/_static/logo.svg" alt="venvcage" width="140">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/giampaolo/venvcage/actions/workflows/tests.yml"><img src="https://github.com/giampaolo/venvcage/actions/workflows/tests.yml/badge.svg?branch=master" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="license: MIT"></a>
  <img src="https://img.shields.io/badge/platform-Linux-lightgrey.svg" alt="platform: Linux">
  <img src="https://img.shields.io/badge/python-3.11+-blue.svg" alt="Python 3.11+">
</p>

# venvcage

A transparent filesystem sandbox for Python virtual environments on Linux.

Most Python projects use dependencies. They run with the same permissions as
your own code. The day one of them turns malicious (a hijacked release, a
typosquat), it can read your SSH and GPG keys, your browser cookies, your other
repos, and send them to a remote server. This is known as a software
**supply chain attack**.

venvcage mitigates this risk by running the project's virtualenv inside a
[bubblewrap] sandbox, **restricting filesystem access to the project
directory**.

## Example

Take a project with a venv made by uv, activated as usual. Its Python can read
your SSH key, like any other program of yours:

```console
$ cd ~/src/myproject
$ source .venv/bin/activate
$ python -c "print(open('/home/me/.ssh/id_rsa').readline())"
-----BEGIN OPENSSH PRIVATE KEY-----
```

Once the venv is caged, the file is not there anymore:

```console
$ venvcage install
installed in /home/me/src/myproject
$ python -c "print(open('/home/me/.ssh/id_rsa').readline())"
FileNotFoundError: [Errno 2] No such file or directory: '/home/me/.ssh/id_rsa'
```

`venvcage install` replaces `.venv/bin/python` with a launcher, which starts
the real interpreter inside the sandbox. Any command that uses the venv's
Python goes through it (`pytest`, `black .`, `python3 -m foo`,
`uv run pytest`), with no command prefix and nothing to remember.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/_static/sandbox-dark.svg">
    <img src="docs/_static/sandbox.svg" alt="What your machine has, next to what the caged Python can reach" width="100%">
  </picture>
</p>

This is what a project gets by default. The home directory is not yours: it
belongs to the venv (`.venv/home`) and starts empty. What is not there looks
like a missing file to the code, not like a permission error.

## The config file

The settings of all the caged projects are in a single file,
`~/.config/venvcage.conf`, with a section per project:

```ini
[~/src/myproject]

# Reads sensors and lists processes.
[~/src/monitor]
ro = /sys
host_pids = true
```

`venvcage install` adds the project's section, and an empty one is enough. A
project that needs more than the defaults (another directory, `/sys`) says so
there. The file lives outside every project, so the code in the sandbox can't
change it and grant itself anything. See
[Configuration](docs/configuration.rst).

## Install

Linux only. It needs Python 3.11+, [uv] 0.11.22+ and [bubblewrap]
(`sudo apt install bubblewrap`). venvcage is not on PyPI yet, install it from
a checkout:

```bash
git clone https://github.com/giampaolo/venvcage.git
cd venvcage
make install
```

On Ubuntu 24.04 bubblewrap may need one more step, see
[Install](docs/install.rst).

## What it doesn't do

The network is open unless you set `network = false` for the project, so code
in the sandbox can still send out what it sees:
the project's source, its `.env`, most of your environment variables.
Installs (`uv sync`, `uv pip install`) run outside the sandbox. Only venvs
made by uv are supported. The rest is in [Security](docs/security.rst).

## Documentation

- [Install](docs/install.rst)
- [Getting started](docs/getting-started.rst)
- [Commands](docs/commands.rst)
- [Configuration](docs/configuration.rst)
- [Recipes](docs/recipes.rst)
- [Performance](docs/performance.rst)
- [Security](docs/security.rst)
- [Similar projects](docs/alternatives.rst)

[bubblewrap]: https://github.com/containers/bubblewrap
[uv]: https://docs.astral.sh/uv/
