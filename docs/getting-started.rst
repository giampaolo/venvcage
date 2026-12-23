Getting started
===============

Cage a project
--------------

The project needs a ``.venv`` created by uv:

.. code-block:: console

    $ cd ~/src/myproject
    $ uv venv                    # create the venv
    $ source .venv/bin/activate  # activate it

To cage it:

.. code-block:: console

    $ venvcage install .
    installed in /home/me/src/myproject

The first time this also creates ``~/.config/venvcage.conf``, with a section
for the project:

.. code-block:: ini

    [defaults]
    ro = ~/.cache/uv
         ~/.local/share/uv/python
         .git
    drop_env = *TOKEN*
               *SECRET*
               *PASSWORD*
               *PASSWD*
               *CREDENTIAL*
               *KEY*

    [~/src/myproject]

There is nothing else to do. From now on the venv's Python starts in the
sandbox, where your home directory is nearly empty. E.g.:

.. code-block:: console

    $ cd ~/src/myproject
    $ source .venv/bin/activate
    $ python -c "import os; print(sorted(os.listdir(os.path.expanduser('~'))))"
    ['.cache', '.local', 'src']

A Python which is not under /usr
--------------------------------

The interpreters downloaded by uv are covered by the defaults above. A venv
built on any other interpreter outside ``/usr`` (pyenv, a build of your own) is
refused, because that interpreter would not exist inside the sandbox:

.. code-block:: console

    $ venvcage install .
    venvcage: /home/me/.pyenv/versions/3.12.8/bin/python3.12 won't be visible in the sandbox: add the directory of that Python to ro in the config

Add its directory to ``~/.config/venvcage.conf``, then run
``venvcage install .`` again:

.. code-block:: ini

    [defaults]
    ro = ~/.cache/uv
         ~/.local/share/uv/python
         .git
         ~/.pyenv/versions

When something is missing
-------------------------

A program which reads a path the sandbox doesn't expose gets the same error it
would get if the path didn't exist. E.g. there is no ``/sys`` inside:

.. code-block:: console

    $ python -c "open('/sys/class/power_supply/BAT0/capacity')"
    FileNotFoundError: [Errno 2] No such file or directory: '/sys/class/power_supply/BAT0/capacity'

In order to let the project see it, list the path in its section, as ``ro``
(read-only) or ``rw`` (read-write):

.. code-block:: ini

    [~/src/myproject]
    ro = /sys

The change applies the next time Python starts. See :doc:`configuration` for
the other keys and :doc:`recipes` for the common cases.

When the venv is recreated
--------------------------

.. warning::

    Recreating the venv (``uv venv``, or ``rm -rf .venv`` followed by
    ``uv sync``) puts the plain interpreter back, and nothing warns you about
    it: Python runs again outside the sandbox.

``venvcage list`` shows it:

.. code-block:: console

    $ venvcage list
    ~/src/myproject  NOT caged

Run ``venvcage install .`` again.

Remove the cage
---------------

.. code-block:: console

    $ venvcage uninstall ~/src/myproject
    uninstalled from /home/me/src/myproject

This puts the plain interpreter back. The project stays in the config file.
