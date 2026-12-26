Recipes
=======

Editable dependencies
---------------------

A package installed with ``uv pip install -e ~/src/otherproject`` stays in its
own directory, which has to be listed or the import fails:

.. code-block:: ini

    [~/src/myproject]
    ro = ~/src/otherproject

Read-only parts of the project
------------------------------

``ro`` also works on paths inside the project, relative to it. venvcage does
this by itself for ``.git``, which keeps a dependency from planting a git hook
that would run later outside the sandbox. Other files which run later can be
added the same way:

.. code-block:: ini

    [~/src/myproject]
    ro = Makefile

A program in the venv which writes to the repository (a test which commits,
say) fails with a read-only ``.git``. ``rw = .git`` makes it writable again.

It protects what's listed, not what doesn't exist yet. With a read-only
``Makefile`` a dependency can still create a ``GNUmakefile`` next to it, and
``make`` picks that one.

Files in /tmp
-------------

``/tmp`` is private. To exchange files with another program, share one
directory of the real one:

.. code-block:: ini

    [~/src/myproject]
    rw = /tmp/myproject

The directory has to exist already, or the line is skipped. ``rw = /tmp``
shares all of it, including the sockets other programs keep there (X11, for
one).

Hardware info and processes
---------------------------

There is no ``/sys`` inside, and ``/proc`` only lists the processes started in
the sandbox. ``ro = /sys`` is for a project which reads sensors, ``host_pids``
for one which monitors processes:

.. code-block:: ini

    [~/src/myproject]
    ro = /sys
    host_pids = true

Only the environment variables you list
---------------------------------------

``drop_env`` leaves out the variables which look like secrets. To go the other
way and pass only the ones you name, drop everything and list those in
``keep_env``:

.. code-block:: ini

    [~/src/myproject]
    drop_env = *
    keep_env = PATH
               HOME
               LANG
               TERM

Bytecode cache
--------------

``.venv`` is read-only, so Python can't save ``.pyc`` files next to the
installed packages. venvcage sends them to ``~/.cache/pycache`` in the
sandbox's home, which is ``.venv/home/.cache/pycache`` on disk.

If ``PYTHONPYCACHEPREFIX`` is set already, that directory is used instead, and
the project's part of it is made writable in the sandbox.

Wheels only
-----------

A package which comes as a source archive is built at install time, by uv and
outside the sandbox, and the build runs the package's own code. uv can be told
to refuse those and install only wheels, which are just unpacked:

.. code-block:: console

    $ export UV_NO_BUILD=1
    $ uv sync
    hint: Wheels are required for `foo` because building from source is
    disabled for all packages (i.e., with `--no-build`)

It applies to ``uv pip install`` and ``uv run --with`` as well. With
``uv sync`` the project itself is still built.

A wheel can still add programs to ``.venv/bin``, which run outside the sandbox
when you start them. See :doc:`security`.

uv has a ``no-build`` setting for this too, but use the environment variable: a
``uv.toml`` in the project wins over the setting, wherever you put it, and the
code in the sandbox can write one.
