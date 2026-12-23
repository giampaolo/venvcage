Usage
=====

Sandbox a project
-----------------

Install the launcher into the project's venv:

.. code-block:: console

    $ venvcage install ~/src/myproject
    installed in /home/me/src/myproject

This also adds the project to ``~/.config/venvcage.conf``, creating the file if
it's missing:

.. code-block:: ini

    [defaults]
    ro = ~/.cache/uv
         ~/.local/share/uv/python

    [~/src/myproject]

That's it:

.. code-block:: console

    $ cd ~/src/myproject
    $ python -c "open('/home/me/.ssh/id_rsa')"
    FileNotFoundError: [Errno 2] No such file or directory: '/home/me/.ssh/id_rsa'

Uninstall
---------

.. code-block:: console

    $ venvcage uninstall ~/src/myproject
    uninstalled from /home/me/src/myproject

This puts the plain interpreter back. The project stays in the config file.

List the projects
-----------------

``venvcage list`` shows the projects in the config file, and whether their venv
still has the launcher:

.. code-block:: console

    $ venvcage list
    ~/src/myproject     caged
    ~/src/otherproject  NOT caged
    ~/src/oldproject    missing

``NOT caged`` is what you get after the venv was recreated. ``broken`` means
the launcher is there but can't be read: recreate the venv and install again.

Shell completion
----------------

``venvcage completion bash`` prints the bash completion. With ``--install`` it
writes it where bash finds it on its own:

.. code-block:: console

    $ venvcage completion bash --install
    wrote /home/me/.local/share/bash-completion/completions/venvcage
