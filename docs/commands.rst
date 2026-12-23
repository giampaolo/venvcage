Commands
========

``venvcage install``
--------------------

.. code-block:: console

    $ venvcage install ~/src/myproject
    installed in /home/me/src/myproject

Replaces ``.venv/bin/python`` of the project with the launcher, and adds the
project to ``~/.config/venvcage.conf``. The file is created if it's missing:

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

It can be run again on a project which is caged already, in which case it
writes the launcher again. This is needed after moving the venvcage checkout.

The venv is left as it is if it can't be caged, e.g. because it was not created
by uv, or because its interpreter would not be visible inside the sandbox.

``venvcage uninstall``
----------------------

.. code-block:: console

    $ venvcage uninstall ~/src/myproject
    uninstalled from /home/me/src/myproject

Puts the plain interpreter back. The project stays in the config file, so a
later ``venvcage install`` finds its settings again.

``venvcage list``
-----------------

Shows the projects in the config file, and the state of their venv:

.. code-block:: console

    $ venvcage list
    ~/src/myproject     caged
    ~/src/otherproject  NOT caged
    ~/src/oldproject    missing
    ~/src/another       broken

``NOT caged`` is what you get after the venv was recreated, or after
``venvcage uninstall``. ``missing`` means the project directory is not there
anymore. ``broken`` means the launcher is there but can't be read: recreate the
venv and install again.

``venvcage completion``
-----------------------

``venvcage completion bash`` prints the bash completion. With ``--install`` it
writes it where bash finds it on its own:

.. code-block:: console

    $ venvcage completion bash --install
    wrote /home/me/.local/share/bash-completion/completions/venvcage

``make install`` does this already.
