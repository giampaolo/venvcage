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

Where the file is gets decided by ``venvcage install``, which writes its path
and the one of your home in the launcher. Setting ``XDG_CONFIG_HOME`` or
``HOME`` later doesn't change the config file or the home directory a caged
Python uses. To move the file, move it first, then run ``venvcage sync`` with
the new ``XDG_CONFIG_HOME`` set. The ``venvcage`` commands themselves look at
the environment you run them from.

Built-in defaults
-----------------

Every project starts from these settings, as if they were in the file:

.. code-block:: ini

    [defaults]
    ro = ~/.cache/uv
         ~/.local/share/uv/python
         .git
    # Variables which look like secrets.
    drop_env = *TOKEN*
               *SECRET*
               *PASSWORD*
               *PASSWD*
               *CREDENTIAL*
               *KEY*
    # The sandbox's home is .venv/home.
    persistent_home = true

They are part of venvcage, so a new version can improve them for the projects
which are caged already. To turn one off:

.. code-block:: ini

    [~/src/myproject]
    # A writable .git.
    rw = .git
    # All the environment variables.
    keep_env = *
    # An empty home at every start.
    persistent_home = false

``venvcage show <project>`` prints what a project ends up with.

Sections
--------

A section is named after the project directory (an absolute path, or one
starting with ``~``), and :doc:`venvcage install <commands>` adds it. An empty
section is enough: the project gets the sandbox described in the
:doc:`home page <index>`, plus what ``[defaults]`` says.

``[defaults]`` applies to every project. What a project lists in ``ro``,
``rw``, ``drop_env``, ``keep_env`` and ``confined_by`` is added to what
``[defaults]`` lists, it doesn't replace it. ``host_pids``, ``persistent_home``
and ``network`` work the other way: the project's value wins, so one can be
turned on in ``[defaults]`` and off for a single project.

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
- a ``rw`` one which contains venvcage's own files, or this file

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
yours. It still can't read their memory or environment, nor reach files outside
the sandbox through ``/proc``: it runs in a user namespace of its own, and from
there the kernel refuses that.

``persistent_home``
-------------------

Inside the sandbox the home directory is not your user's home. It's
``.venv/home``, so what a program writes there (a cache, the history of the
Python prompt) is found again at the next run, and goes away with the venv. To
get an empty home at every start instead, kept in memory:

.. code-block:: ini

    [~/src/myproject]
    persistent_home = false

Python then can't save the ``.pyc`` files of the installed packages and
compiles them at every start, unless ``PYTHONPYCACHEPREFIX`` is set.

``network``
-----------

The sandbox uses your network as it is. A project which doesn't need it can
have it turned off:

.. code-block:: ini

    [~/src/myproject]
    network = false

The code is then left with a loopback interface of its own: a test which starts
a server on ``127.0.0.1`` and connects to it still works, but nothing outside
is reachable, including what listens on ``127.0.0.1`` on your machine and the X
server. ``uv sync`` and ``uv run --with`` still download, since uv itself runs
outside.

``drop_env`` and ``keep_env``
-----------------------------

``drop_env`` lists the environment variables which are not passed on to the
sandbox, by name, where ``*`` stands for anything and case doesn't matter. What
you list is added to the built-in patterns above.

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
used as usual. ``unconfined`` is not a profile and is refused: it would skip
the sandbox for every program which runs under no profile at all.
