Security model
==============

What the sandbox sees
---------------------

.. list-table::
   :header-rows: 1

   * - Path
     - Access
   * - the project directory
     - read-write
   * - its ``.venv``
     - read-only
   * - ``/usr``, ``/etc``
     - read-only
   * - home
     - empty
   * - ``/tmp``
     - private
   * - D-Bus, keyring, ssh-agent
     - not there
   * - other processes
     - not visible
   * - network
     - open

What it doesn't protect from
----------------------------

- **The network is open.** Code in the sandbox can't read your keys, but it
  can send out what it does see: the project's source, its ``.env``, the
  tokens in your environment variables. It also reaches what listens on
  ``127.0.0.1``: a database, a dev server.
- **Project files that run later, outside.** A dependency can still edit the
  ``Makefile``, ``setup.py`` or a git hook, and those run unsandboxed the next
  time you use them. See :doc:`recipes` for a way to cover the hooks.
- **Abstract sockets.** They belong to the network namespace, which is
  shared, so the X server (Xwayland included) stays reachable.
- **Installs.** ``uv sync``, ``uv pip install`` and source builds run outside
  the sandbox.
- **Other programs in .venv/bin.** Only Python is caged. A package can
  ship a plain executable named ``git`` or ``make``, and with the venv
  activated that is the one your shell runs, outside the sandbox.
- **PATH or LD_LIBRARY_PATH pointing into the project.** The code
  can leave a program or a library there, and it gets loaded outside the
  sandbox, by the launcher too.
- **A recreated venv.** ``uv venv`` puts the plain interpreter back, silently.
  ``uv sync``, ``uv lock``, ``uv pip install`` and ``uv run`` don't.

Limitations
-----------

- Linux only.
- Only venvs laid out the way uv makes them (``bin/python`` is a symlink to
  the interpreter). A venv made by ``python -m venv`` is refused.
- ``pip install`` from inside the venv fails, ``.venv`` is read-only. Install
  with uv, which runs outside.
- Python can't cache bytecode for the installed packages, unless
  ``PYTHONPYCACHEPREFIX`` is set.
- ``.venv`` must be a real directory, not a symlink.
- ``venvcage.py`` can't be inside a project it cages or inside a ``rw`` path,
  since it runs outside the sandbox. This matters with an editable install.
- No host processes and no ``/sys`` inside, unless asked for (``host_pids``,
  ``/sys`` in ``ro``).
- It can't start from a program that is itself confined in a way that
  forbids user namespaces (an editor under AppArmor, a container), unless the
  profile is listed in ``confined_by``.
