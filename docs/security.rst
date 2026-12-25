Security
========

What a caged venv can see
-------------------------

- the project directory, read-write
- its ``.venv`` and ``.git``, read-only
- ``/usr`` and ``/etc``, read-only
- the uv cache and the interpreters downloaded by uv, read-only
- a home directory of its own, read-write. It is ``.venv/home`` on disk, so
  what is written there is found again at the next run, and goes away with the
  venv. ``persistent_home = false`` makes it an empty one at every start
- the paths listed in the :doc:`config file <configuration>`
- your environment variables, except those with ``TOKEN``, ``SECRET``,
  ``PASSWORD``, ``CREDENTIAL`` or ``KEY`` in the name
- the network

The rest is not there. ``/tmp`` is an empty one, ``/dev`` has the basic devices
only, and ``/run`` holds nothing but the DNS resolver's files, hence no D-Bus,
keyring or SSH agent socket. ``/proc`` lists only the processes started inside.

What keeps it that way
----------------------

- **.venv is read-only**, except for the ``home`` directory in it. A package
  can't replace the launcher, or patch another package. It also can't touch
  uv's cache, which every other venv shares, and to which the installed files
  may be hard-linked.
- **The config file is out of reach.** It lives outside every project, and a
  ``rw`` path which contains it is refused. The same goes for venvcage's own
  files. The launcher holds the path of the config file and of your home, so a
  file in the project which sets ``XDG_CONFIG_HOME`` or ``HOME`` for the next
  start (an editor's settings, a ``.env``) changes nothing.
- **The launcher looks nothing up in PATH.** It holds the full path of its
  interpreter and of venvcage's own file, and ``bwrap`` is taken from
  ``/usr/bin``. A package which ships an executable with one of those names
  changes nothing.
- **What uv builds on the venv is caged too.** ``uv run --with`` and
  ``uv run --isolated`` make a throwaway environment on the venv's base
  interpreter. In a caged venv that is a second launcher, in ``.venv/base``, so
  the new environment starts in the same sandbox.
- **It fails closed.** If the sandbox can't start, the config can't be parsed
  or the project is not listed in it, Python doesn't start. The exceptions are
  ``confined_by``, which you opt into, and the builds started by uv (see
  below).

What it doesn't protect from
----------------------------

- **The network is open.** Code in the sandbox can't read your keys, but it can
  send out what it does see: the project's source, its ``.env``, a secret in an
  environment variable with a plain name. It also reaches what listens on
  ``127.0.0.1``: a database, a dev server.
- **Project files that run later, outside.** A dependency can still edit the
  ``Makefile`` or ``setup.py``, and those run unsandboxed the next time you use
  them. ``.git`` is read-only by default, which covers the git hooks. See
  :doc:`recipes` for the rest.
- **What stays in the sandbox's home.** A file left there by a dependency is
  still there at the next run of the same project, unless ``persistent_home``
  is off.
- **Installs.** ``uv sync``, ``uv pip install`` and source builds run outside
  the sandbox, with all your environment variables. A build starts through the
  launcher, which lets it out when it finds the variable uv sets for its builds
  (``UV_INTERNAL__BUILD_DIR``, uv 0.11.22 or later). The variable is all it
  goes by: ``uv run --with`` started with it set runs outside too. With an
  older uv a build stays in the sandbox and fails, since it can't write in uv's
  cache.
- **Other programs in .venv/bin.** What the caged Python starts is in the
  sandbox too, but a package can ship a plain executable named ``git`` or
  ``make``, and with the venv activated that is the one your shell runs,
  outside the sandbox.
- **A Python which is not the venv's.** With the venv not activated,
  ``python3`` in a caged project is the system one, and it runs outside the
  sandbox.
- **A recreated venv.** Recreating the venv puts the plain interpreter back,
  and nothing says that the cage is gone. ``uv venv`` does it when asked
  (recent versions of uv want a confirmation, or ``--clear``). ``uv sync`` and
  ``uv run`` do it on their own when the venv's Python no longer matches what
  the project asks for. uv doesn't recognize the Python of a caged venv by its
  path (``-p /usr/bin/python3.14``, ``UV_PYTHON``), nor as one of its own
  (``--managed-python``), so those recreate it too: give the version instead
  (``-p 3.14``). ``venvcage list`` shows it.
- **PATH, LD_LIBRARY_PATH or LD_PRELOAD pointing into the project.** The code
  can leave a program or a library there, and it gets loaded outside the
  sandbox, by the launcher too.
- **The terminal, on older kernels.** Before Linux 6.2, or with the
  ``dev.tty.legacy_tiocsti`` sysctl set to 1, a program can type into the
  terminal it was started from, and so run commands in your shell.
- **Abstract sockets.** They belong to the network namespace, which is shared,
  so the X server (Xwayland included) stays reachable.

Limitations
-----------

- Linux only.
- Only venvs laid out the way uv makes them (``bin/python`` is a symlink to the
  interpreter). A venv made by ``python -m venv`` is refused.
- ``pip install`` from inside the venv fails, ``.venv`` is read-only. Install
  with uv, which runs outside.
- ``.venv`` must be a real directory, not a symlink. The same goes for
  ``.venv/bin`` and ``.venv/home``.
- venvcage's own files can't be inside a project it cages.
- It can't start from a program that is itself confined in a way that forbids
  user namespaces (an editor under AppArmor, a container), unless the profile
  is listed in ``confined_by``.
