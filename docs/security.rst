Security
========

What a caged venv can see
-------------------------

- the project directory, read-write
- its ``.venv``, read-only
- ``/usr`` and ``/etc``, read-only
- the paths listed in the :doc:`config file <configuration>`. By default the uv
  cache and the interpreters downloaded by uv, read-only
- your environment variables
- the network

The rest is not there. The home directory and ``/tmp`` are empty ones, ``/dev``
has the basic devices only, and ``/run`` holds nothing but the DNS resolver's
files, hence no D-Bus, keyring or SSH agent socket. ``/proc`` lists only the
processes started inside.

What keeps it that way
----------------------

- **.venv is read-only.** A package can't replace the launcher, or patch
  another package. It also can't touch uv's cache, to which the installed files
  are hard-linked, and which every other venv shares.
- **The config file is out of reach.** It lives outside every project, and a
  ``rw`` path which contains it is refused. The same goes for ``venvcage.py``.
- **Nothing is looked up in PATH.** The launcher holds the full path of
  ``venvcage.py``, and ``bwrap`` is taken from ``/usr/bin``. A package which
  ships an executable with one of those names changes nothing.
- **It fails closed.** If the sandbox can't start, the config can't be parsed
  or the project is not listed in it, Python doesn't start. The one exception
  is ``confined_by``, which you opt into.

What it doesn't protect from
----------------------------

- **The network is open.** Code in the sandbox can't read your keys, but it can
  send out what it does see: the project's source, its ``.env``, the tokens in
  your environment variables. It also reaches what listens on ``127.0.0.1``: a
  database, a dev server.
- **Project files that run later, outside.** A dependency can still edit the
  ``Makefile``, ``setup.py`` or a git hook, and those run unsandboxed the next
  time you use them. See :doc:`recipes` for a way to cover the hooks.
- **Installs.** ``uv sync``, ``uv pip install`` and source builds run outside
  the sandbox.
- **Other programs in .venv/bin.** Only Python is caged. A package can ship a
  plain executable named ``git`` or ``make``, and with the venv activated that
  is the one your shell runs, outside the sandbox.
- **A Python which is not the venv's.** With the venv not activated,
  ``python3`` in a caged project is the system one, and it runs outside the
  sandbox.
- **A recreated venv.** ``uv venv`` puts the plain interpreter back, silently.
  ``uv sync``, ``uv lock``, ``uv pip install`` and ``uv run`` don't.
- **PATH or LD_LIBRARY_PATH pointing into the project.** The code can leave a
  program or a library there, and it gets loaded outside the sandbox, by the
  launcher too.
- **Abstract sockets.** They belong to the network namespace, which is shared,
  so the X server (Xwayland included) stays reachable.

Limitations
-----------

- Linux only.
- Only venvs laid out the way uv makes them (``bin/python`` is a symlink to the
  interpreter). A venv made by ``python -m venv`` is refused.
- ``pip install`` from inside the venv fails, ``.venv`` is read-only. Install
  with uv, which runs outside.
- ``.venv`` must be a real directory, not a symlink.
- ``venvcage.py`` can't be inside a project it cages.
- It can't start from a program that is itself confined in a way that forbids
  user namespaces (an editor under AppArmor, a container), unless the profile
  is listed in ``confined_by``.
