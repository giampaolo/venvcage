Performance
===========

The cage costs about 30 ms every time the venv's Python starts, and nothing
after that. These are the medians printed by ``make bench`` on an Intel
i9-13900H laptop, with Python 3.14:

.. list-table::
   :header-rows: 1

   * - Command
     - Plain venv
     - Caged venv
   * - ``python -c pass``
     - 14 ms
     - 48 ms
   * - ``python -c "import pytest"``
     - 102 ms
     - 143 ms
   * - a script starting 20 child Pythons
     - 337 ms
     - 379 ms

Where the 30 ms go
------------------

About half is the launcher, which is a second Python starting before the real
one. bubblewrap takes some 6 ms to set the sandbox up. The rest is reading the
config file and working out what to mount.

Once Python runs there is no extra cost: the files it sees are the real ones,
and system calls are not filtered.

Child processes
---------------

A Python started from inside the sandbox (``subprocess``, ``multiprocessing``,
the workers of pytest-xdist) doesn't go through the launcher again, since it is
in the sandbox already. That is why 20 child Pythons cost the same 30 ms or so
as one.

Bytecode
--------

``.venv`` is read-only, so venvcage keeps the ``.pyc`` files of each caged
project in a directory of its own. Without it the ``import pytest`` above takes
315 ms, as pytest gets compiled at every start.

The first start after caging is slower, while that directory fills: 540 ms for
``import pytest``.

If you set ``PYTHONPYCACHEPREFIX`` yourself, the standard library's part of
that directory is read-only in the sandbox, so it is only filled by a Python
running outside of it. With an empty directory the standard library is compiled
at every start, which takes longer than having no cache at all.
