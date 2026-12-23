Configuration
=============

The file
--------

The configuration lives in ``~/.config/venvcage.conf``. Every sandboxed project
has a section there, named after its directory.
:doc:`venvcage install <commands>` adds it.

A project that needs more than its own directory says so in its section.
``[defaults]`` applies to every project:

.. code-block:: ini

    [defaults]
    ro = ~/.local/share/uv/python

    [~/src/myproject]
    ro = ~/src/otherproject
    rw = ~/.cache/myproject

The file lives outside every project, so sandboxed code can't see it and can't
grant itself anything.

``ro`` and ``rw``
-----------------

``ro`` paths are read-only, ``rw`` paths read-write. A path that doesn't exist
is skipped. Several paths go one per line:

.. code-block:: ini

    [~/src/myproject]
    ro = ~/src/otherproject
         ~/src/another

``host_pids``
-------------

The sandbox has its own PID namespace: ``/proc`` is there, but it lists only
the processes started inside. A project that has to see the others (a process
monitor, say) can ask to share the host's:

.. code-block:: ini

    [~/src/myproject]
    host_pids = true

The code can then read the command line of every process and send signals to
yours. It still can't read their memory, environment or files.

``confined_by``
---------------

bubblewrap can't start from a program whose AppArmor profile forbids user
namespaces (an editor you confined yourself, for example). ``confined_by``
lists the profiles under which venvcage skips the sandbox and starts the real
interpreter, since the profile is already doing the job:

.. code-block:: ini

    [defaults]
    confined_by = my-editor

There the code sees what that profile lets it see, which is usually more than
the project directory.

A profile in complain mode doesn't count: it blocks nothing, so the sandbox is
used as usual.
