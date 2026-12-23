Configuration
=============

The configuration lives in ``~/.config/venvcage.conf`` (or under
``$XDG_CONFIG_HOME`` if that is set). It is an INI file, with a section for
every caged project and a ``[defaults]`` one:

.. code-block:: ini

    [defaults]
    ro = ~/.pyenv/versions

    [~/src/myproject]
    ro = ~/src/otherproject
    rw = ~/.cache/myproject

    # Reads sensors and lists processes.
    [~/src/monitor]
    ro = /sys
    host_pids = true

The file lives outside every project, and it can't be in a ``rw`` path, so the
code in the sandbox can't change it and grant itself anything. It is read every
time Python starts, meaning a change applies to the next run, with no need to
install again.

Built-in defaults
-----------------

Some settings apply to every project without being in the file:

- the uv cache (``~/.cache/uv``) and the interpreters downloaded by uv
  (``~/.local/share/uv/python``) are visible, read-only
- the project's ``.git`` is read-only, so that a dependency can't plant a git
  hook
- the environment variables which look like secrets are not passed on. See
  ``drop_env`` below

They are part of venvcage and not written in the file, so a new version can
improve them for the projects which are caged already. Two of them can be
turned off, for one project or in ``[defaults]`` for all:

.. code-block:: ini

    [~/src/myproject]
    # A writable .git.
    rw = .git
    # All the environment variables.
    keep_env = *

Sections
--------

A section is named after the project directory, and
:doc:`venvcage install <commands>` adds it. An empty section is enough: the
project gets the sandbox described in the :doc:`home page <index>`, plus what
``[defaults]`` says.

``[defaults]`` applies to every project. What a project lists in ``ro``,
``rw``, ``drop_env``, ``keep_env`` and ``confined_by`` is added to what
``[defaults]`` lists, it doesn't replace it. ``host_pids`` works the other way:
the project's value wins, so it can be turned on in ``[defaults]`` and off for
a single project.

A caged venv whose project is not in the file doesn't start. The same goes for
a file which can't be parsed, or which has a key venvcage doesn't know:

.. code-block:: console

    $ python
    venvcage: /home/me/.config/venvcage.conf: unknown key 'foo' in [defaults]

A comment is a line starting with ``#``. It can't follow a value on the same
line.

``ro`` and ``rw``
-----------------

Paths the project can see, besides its own directory: ``ro`` ones are
read-only, ``rw`` ones read-write. Several paths go one per line:

.. code-block:: ini

    [~/src/myproject]
    ro = ~/src/otherproject
         ~/src/another

A relative path is taken from the project directory, so ``ro = .git`` in
``[defaults]`` covers the ``.git`` of every project. A path which doesn't exist
is skipped.

When a path is inside another one each keeps its own mode, e.g. a ``ro``
directory inside a ``rw`` one stays read-only. A path which you list as both
``ro`` and ``rw`` is read-only.

Some paths are refused, and Python doesn't start:

- one which contains the project's ``.venv``, or is inside it
- one inside the project which is a symlink, or goes through one
- a ``rw`` one which contains ``venvcage.py`` itself, or this file

``ro`` also works on a path inside the project, which is otherwise writable.
See :doc:`recipes`.

``host_pids``
-------------

The sandbox has its own PID namespace: ``/proc`` is there, but it lists only
the processes started inside. A project which has to see the others (a process
monitor, say) can ask to share the host's:

.. code-block:: ini

    [~/src/myproject]
    host_pids = true

The code can then read the command line of every process and send signals to
yours. It still can't read their memory, environment or files.

``drop_env`` and ``keep_env``
-----------------------------

``drop_env`` lists the environment variables which are not passed on to the
sandbox, by name, where ``*`` stands for anything and case doesn't matter.
These patterns are built in:

.. code-block:: ini

    drop_env = *TOKEN*
               *SECRET*
               *PASSWORD*
               *PASSWD*
               *CREDENTIAL*
               *KEY*

What you list in ``drop_env`` is added to them.

A project which needs one of those variables lists it in ``keep_env``, which
takes names and patterns the same way:

.. code-block:: ini

    [~/src/myproject]
    keep_env = GITHUB_TOKEN

``keep_env`` always wins over ``drop_env``, wherever the two are listed.

This goes by the name only. A password inside a variable called
``DATABASE_URL`` is passed on.

``confined_by``
---------------

bubblewrap can't start from a program whose AppArmor profile forbids user
namespaces (an editor you confined yourself, for example). ``confined_by``
lists the profiles under which venvcage skips the sandbox and starts the real
interpreter:

.. code-block:: ini

    [defaults]
    confined_by = my-editor

There the profile is the only thing isolating the code, which sees what the
profile lets it see. That is usually more than the project directory.

A profile in complain mode doesn't count: it blocks nothing, so the sandbox is
used as usual.
