Commands
========

``install``, ``uninstall`` and ``show`` take the project directory. Without it
they work on the nearest project: the current directory, or the first of its
parents, which holds a ``.venv``:

.. code-block:: console

    $ cd ~/src/myproject/src
    $ venvcage install
    installed in /home/me/src/myproject

The output is colored when it goes to a terminal. Set ``NO_COLOR`` to turn that
off.

``install``
--------------------

.. code-block:: console

    $ venvcage install ~/src/myproject
    installed in /home/me/src/myproject

Replaces ``.venv/bin/python`` of the project with the launcher, and adds the
project to ``~/.config/venvcage.conf``. The file is created if it's missing:

.. code-block:: ini

    [~/src/myproject]

A second launcher is written in ``~/.local/share/venvcage``, in a directory
named after the project: the environments uv builds on the venv
(``uv run --with``) start through it. ``venvcage uninstall`` removes it.

It can be run again on a project which is caged already, in which case it
writes the launcher again.

The venv is left as it is if it can't be caged, e.g. because it was not created
by uv, or because its interpreter would not be visible inside the sandbox.

``uninstall``
----------------------

.. code-block:: console

    $ venvcage uninstall ~/src/myproject
    uninstalled from /home/me/src/myproject

Puts the plain interpreter back, and removes the project's section from the
config file. If the section had settings, they are printed, so they can be
pasted back later.

The sandbox's home (``.venv/home``) is deleted too, with all it holds, as
:ref:`clean <clean>` does.

``sync``
-----------------

Cages every project listed in the config file. It installs the launcher where
it's missing (a new machine, a venv which was recreated) and writes it again
where it's stale:

.. code-block:: console

    $ venvcage sync
    ~/src/myproject     ok
    ~/src/otherproject  caged
    ~/src/monitor       updated
    ~/src/oldproject    failed: no .venv in /home/me/src/oldproject

Run it also after installing venvcage in another place (e.g. from PyPI instead
of a checkout), or after the Python it runs on changed. The launchers hold the
full path of venvcage's files, and nothing updates them at install time.
Upgrading venvcage in place normally needs nothing, unless the new version
writes a different launcher: ``venvcage list`` shows those as ``stale``. A
stale launcher keeps working the way the older version did, or refuses to start
and tells you to sync, so it's worth running ``venvcage sync`` after every
upgrade.

``ok`` means there was nothing to do. It doesn't start the venvs:
``venvcage check`` does that. The exit status is 1 if a project couldn't be
caged. To stop caging one, use ``venvcage uninstall``, which also takes it out
of the config.

With ``--dry-run`` it changes nothing, and says what it would do:

.. code-block:: console

    $ venvcage sync --dry-run
    ~/src/myproject     ok
    ~/src/otherproject  would cage
    ~/src/monitor       would update

The exit status is then 1 if a project is out of sync or can't be caged, and 0
otherwise, which makes it usable in a script.

``list``
-----------------

Shows the projects in the config file, and the state of their venv:

.. code-block:: console

    $ venvcage list
    ~/src/myproject     caged
    ~/src/otherproject  NOT caged
    ~/src/oldproject    missing
    ~/src/another       broken
    ~/src/monitor       stale

``NOT caged`` is what you get after the venv was recreated. ``missing`` means
the project directory is not there anymore. ``broken`` means the launcher is
there but can't be read, e.g. because another version of venvcage wrote it.
``venvcage sync`` writes it again, taking the interpreter from the venv's
``pyvenv.cfg``. If that fails too, recreate the venv. You also get ``broken``
for a venv made from a caged Python
(``uv venv --allow-existing -p .venv/bin/python``): recreate that one too.
``stale`` means the launcher was written by a venvcage which is somewhere else,
or by an older one: it may still work, and ``venvcage sync`` writes it again.

``show``
-----------------

Prints the settings a project ends up with, once the built-in defaults, your
``[defaults]`` and the project's own section are put together:

.. code-block:: console

    $ venvcage show ~/src/monitor
    [~/src/monitor]
    ro = ~/.cache/uv
         ~/.local/share/uv/python
         ~/src/monitor/.git
         /sys
    rw =
    confined_by =
    drop_env = *TOKEN*
               *SECRET*
               *PASSWORD*
               *PASSWD*
               *CREDENTIAL*
               *KEY*
    keep_env =
    host_pids = true
    persistent_home = true

It also points out what looks like a mistake in the config: a path which
doesn't exist (those are skipped when Python starts), one which is built in
already, one listed as both ``ro`` and ``rw``:

.. code-block:: console

    $ venvcage show ~/src/monitor > /dev/null
    warning: ro = ~/dataa doesn't exist, it's skipped

``check``
-----------------

Starts the Python of every caged venv in the config, and says which ones don't
work and why:

.. code-block:: console

    $ venvcage check
    ~/src/myproject     ok
    ~/src/otherproject  NOT caged
    ~/src/monitor       failed: the launcher's Python is gone (/usr/bin/python3.12), run venvcage install again
    warning: ~/src/monitor: ro = ~/dataa doesn't exist, it's skipped

The warnings are the ones of ``venvcage show``, for all the projects. There is
one more about the machine, in case the kernel lets a caged program
:doc:`type into your terminal <security>`. The exit status is 1 if a venv
failed to start, or if a project in the config is not caged (``NOT caged``,
``broken`` or ``missing``).

.. _clean:

``clean``
-----------------

Removes the sandbox's home of a project (``.venv/home``) with all it holds:
caches, compiled ``.pyc`` files, and the settings and history which programs
saved there.

.. code-block:: console

    $ venvcage clean ~/src/myproject
    removed /home/me/src/myproject/.venv/home

The project must be listed in the config. The directory comes back at the next
start of Python, which is slower that one time because the ``.pyc`` files are
compiled again. Run it when no program of that project is running.

With ``--all`` it does this for every project in the config. A project which
can't be cleaned doesn't stop the others, and the exit status is then 1.

``run``
-------------

Runs any command in the sandbox of a project, with its venv activated:

.. code-block:: console

    $ cd ~/src/myproject
    $ venvcage run make test
    $ venvcage run cat ~/.ssh/id_rsa
    cat: /home/me/.ssh/id_rsa: No such file or directory

The command gets what Python gets in that project: the same files, the same
home, the same environment variables. This is for what doesn't start from
``.venv/bin/python`` (``make``, ``npm``, a script), and to look at what the
sandbox can see.

The project is the one around the current directory, or the one given with
``--project``. It must be listed in the config, but it doesn't need to be
caged. The exit status is the one of the command.

Under an AppArmor profile listed in ``confined_by`` Python starts without the
sandbox, while ``run`` refuses to start.

``shell``
-----------------

The same as ``venvcage run bash``:

.. code-block:: console

    $ venvcage shell
    (caged) me@host:~/src/myproject$

The home is the one of the sandbox, so your ``~/.bashrc``, your aliases and
your history are not there. The history of the sandbox is kept between
sessions, in ``.venv/home``.

``completion``
-----------------------

``venvcage completion bash`` prints the bash completion. With ``--install`` it
writes it where bash finds it on its own:

.. code-block:: console

    $ venvcage completion bash --install
    wrote /home/me/.local/share/bash-completion/completions/venvcage

``make install`` does this already.
