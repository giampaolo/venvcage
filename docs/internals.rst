How it works
============

venvcage replaces ``.venv/bin/python`` with a launcher. Every way of starting
the venv's Python goes through that file, so all of these are sandboxed, with
no command prefix and nothing to remember:

.. code-block:: console

    pytest
    python -m foo
    uv run pytest
    source .venv/bin/activate && python
    make test

The launcher starts the real interpreter inside a `bubblewrap`_ sandbox. What
the code sees in there is listed in :doc:`security`.

``.venv`` is read-only because uv hard-links the installed packages to its
cache, which every other venv shares: a file changed in one venv would change
in all of them.

.. _bubblewrap: https://github.com/containers/bubblewrap
