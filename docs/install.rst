Install
=======

Requirements
------------

Linux, Python 3.11+, `uv`_ 0.11.22+, `bubblewrap`_ and Git. On Debian / Ubuntu:

.. code-block:: bash

    sudo apt install bubblewrap

Ubuntu 24.04 may need :ref:`one more step <ubuntu-24.04>`.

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

.. _ubuntu-24.04:

On Ubuntu 24.04
---------------

Ubuntu restricts unprivileged user namespaces, which bubblewrap is built on.
Since 25.04 it also ships an AppArmor profile which lets ``bwrap`` use them,
and there is nothing to do. On a stock 24.04 the profile is not loaded, so the
caged Python doesn't start:

.. code-block:: console

    $ python -c pass
    bwrap: setting up uid map: Permission denied

The profile comes with the ``apparmor-profiles`` package, and can be loaded by
hand:

.. code-block:: console

    $ sudo apt install apparmor-profiles
    $ sudo cp /usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/
    $ sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict

It applies to any program which runs ``bwrap``, not just to venvcage. When
Ubuntu loaded it by default on 24.04 some Flatpak apps `stopped working`_, and
the change was taken back. To remove it again:

.. code-block:: console

    $ sudo apparmor_parser -R /etc/apparmor.d/bwrap-userns-restrict
    $ sudo rm /etc/apparmor.d/bwrap-userns-restrict

The other way is to turn the restriction off for the whole system, which gives
the protection up for every program. The `release notes`_ of 24.04 say how.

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
.. _release notes: https://documentation.ubuntu.com/release-notes/24.04/
.. _stopped working: https://bugs.launchpad.net/ubuntu/noble/+source/apparmor/+bug/2072811
.. _uv: https://docs.astral.sh/uv/
