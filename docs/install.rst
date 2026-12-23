Install
=======

Requirements
------------

Linux, Python 3.11+ and `bubblewrap`_. On Debian / Ubuntu:

.. code-block:: console

    sudo apt install bubblewrap

From a checkout
---------------

venvcage is not on PyPI yet. Install it from a checkout, as a tool:

.. code-block:: console

    git clone https://github.com/giampaolo/venvcage.git
    cd venvcage
    make install

This installs venvcage as a uv tool, on the system Python. The ``venvcage``
command ends up in ``~/.local/bin``. It also installs the bash completion
(``venvcage completion bash --install``).

.. _bubblewrap: https://github.com/containers/bubblewrap
