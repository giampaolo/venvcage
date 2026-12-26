Similar projects
================

- `sandbox-venv`_ is the closest one: it also wraps what is in ``.venv/bin``
  with bubblewrap, so the usual commands are sandboxed without a prefix. That
  includes ``pip``, hence the installs. It is configured through environment
  variables, and a ``.env`` file in the project.
- `senv`_ sits on top of uv and has its own commands (``senv sync``,
  ``senv run pytest``). Installs run in a sandbox which only reaches the
  package registry, and the code runs with no network by default. Linux and
  macOS.
- `hozo`_ is not specific to Python. You prefix the command
  (``hozo +untrusted -- make test``) and pick the profiles to apply. Network
  access is denied by default. Linux and macOS.
- `drop`_ is not specific to Python either. ``drop run`` starts a sandboxed
  shell, and its firewall asks before a program connects to a new destination.

venvcage can only turn the network off as a whole (``network = false``), and
doesn't sandbox the installs. If you need to filter the network or to sandbox
the installs, use one of these.

.. _drop: https://github.com/wrr/drop
.. _hozo: https://pypi.org/project/hozo/
.. _sandbox-venv: https://github.com/sandbox-utils/sandbox-venv
.. _senv: https://github.com/h5i-dev/senv
