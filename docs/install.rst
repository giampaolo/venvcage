Install
=======

Requirements
------------

Linux, Python 3.11+, `uv`_, `bubblewrap`_ and Git. On Debian / Ubuntu:

.. code-block:: bash

    sudo apt install bubblewrap

From a Git checkout
-------------------

venvcage is not on PyPI yet. To install it:

.. code-block:: bash

    git clone https://github.com/giampaolo/venvcage.git
    cd venvcage
    make install

This installs venvcage as a uv tool, along with Bash completion. The
``venvcage`` command is available in ``~/.local/bin`` by default. Keep the
checkout, as the installation is editable.

Uninstall
---------

Before uninstalling venvcage, restore the original Python interpreter in each
caged project, otherwise its virtualenv will stop working. Use
``venvcage list`` to see which projects are caged.

.. code-block:: bash

    venvcage uninstall ~/src/myproject

Then, from the Git checkout:

.. code-block:: bash

    make uninstall

.. _bubblewrap: https://github.com/containers/bubblewrap
.. _uv: https://docs.astral.sh/uv/
