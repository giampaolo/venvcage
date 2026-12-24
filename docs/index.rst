venvcage
========

A transparent filesystem sandbox for Python virtual environments on Linux.

The problem
-----------

Most Python projects use dependencies. They run with the same permissions as
your own code. The day one of them turns malicious (a hijacked release, a
typosquat), it can read your SSH and GPG keys, your browser cookies, your other
repos, and send them to a remote server. This is known as a software
**supply chain attack**.

venvcage mitigates this risk by running the project's virtualenv inside a
`bubblewrap`_ sandbox,
**restricting filesystem access to the project directory**.

It is for developers who want to keep their local development workflow simple
and gain filesystem isolation without resorting to Docker or virtual machines.

How it works
------------

``venvcage install`` replaces ``.venv/bin/python`` with a launcher, which
starts the real Python interpreter inside the sandbox.

Take a project with a fresh venv, activated as usual. Its Python can read your
SSH key, like any other program of yours:

.. code-block:: console

    $ cd ~/src/myproject
    $ uv venv                    # create the venv
    $ source .venv/bin/activate  # activate it
    $ python -c "print(open('/home/me/.ssh/id_rsa').readline())"
    -----BEGIN OPENSSH PRIVATE KEY-----

Once the venv is caged, the file is not there anymore:

.. code-block:: console

    $ venvcage install
    installed in /home/me/src/myproject
    $ python -c "print(open('/home/me/.ssh/id_rsa').readline())"
    FileNotFoundError: [Errno 2] No such file or directory: '/home/me/.ssh/id_rsa'

Any command that uses the venv's Python goes through that launcher, including
scripts installed by dependencies. With the venv activated, all of these are
automatically sandboxed, with no command prefix and nothing to remember:

.. code-block:: bash

    pytest
    black .
    python3 -m foo
    uv run pytest

What the caged venv can see
---------------------------

By default, the code inside the sandbox can access:

- the project directory (read-write)
- its ``.venv`` and ``.git`` (read-only)
- system directories such as ``/usr`` and ``/etc`` (read-only)
- the network

Your home directory is replaced by one which belongs to the venv and starts
empty, ``/tmp`` is private, and the usual D-Bus, keyring and SSH agent sockets
are not exposed. Other processes on the machine are not visible either.

The config file
---------------

The settings of all the caged projects are in a single file,
``~/.config/venvcage.conf``, with a section per project:

.. code-block:: ini

    [~/src/myproject]

    # Reads sensors and lists processes.
    [~/src/monitor]
    ro = /sys
    host_pids = true

``venvcage install`` adds the project's section, and an empty one is enough. A
project that needs more than the defaults (another directory, ``/sys``) says so
there. The file lives outside every project, so the code in the sandbox can't
change it and grant itself anything. See :doc:`configuration`.

What it doesn't do
------------------

The network is open, so code in the sandbox can still send out what it sees:
the project's source, its ``.env``, most of your environment variables.
Installs (``uv sync``, ``uv pip install``) run outside the sandbox, and so do
``uv run --with`` and ``uv run --isolated`` (plain ``uv run`` is caged). Only
venvs made by uv are supported. The rest is in :doc:`security`.

.. toctree::
   :hidden:

   install
   getting-started
   commands
   configuration
   recipes
   performance
   security
   alternatives

.. _bubblewrap: https://github.com/containers/bubblewrap
