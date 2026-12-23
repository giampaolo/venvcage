Recipes
=======

A Python that isn't under /usr
------------------------------

If the venv's interpreter isn't under ``/usr`` (a Python installed by pyenv, a
build of your own), its directory has to be listed. ``venvcage install`` tells
you when it's missing. The Pythons downloaded by uv are in the defaults
already:

.. code-block:: ini

    [defaults]
    ro = ~/.cache/uv
         ~/.local/share/uv/python
         ~/.pyenv/versions

Read-only parts of the project
------------------------------

``ro`` also works on paths inside the project, which is otherwise writable.
This keeps a dependency from planting a git hook that would run later, outside
the sandbox:

.. code-block:: ini

    [~/src/myproject]
    ro = ~/src/myproject/.git

It protects what's listed, not what doesn't exist yet. With a read-only
``Makefile`` a dependency can still create a ``GNUmakefile`` next to it, and
``make`` picks that one.

A path listed here can't be a symlink or go through one. The code inside could
point the symlink somewhere else, and the next start would mount that place.
Python doesn't start in that case.

Shared /tmp
-----------

``/tmp`` is private. To share the real one:

.. code-block:: ini

    [~/src/myproject]
    rw = /tmp

Hardware info
-------------

There is no ``/sys`` inside. A project that reads sensors, batteries or CPU
topology needs it:

.. code-block:: ini

    [~/src/myproject]
    ro = /sys
