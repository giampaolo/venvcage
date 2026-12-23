Usage
=====

Sandbox a project
-----------------

Install the launcher into the project's venv:

.. code-block:: console

    venvcage install ~/src/myproject
    venvcage: installed in /home/me/src/myproject

This also adds the project to ``~/.config/venvcage.toml``, creating the file
if it's missing:

.. code-block:: toml

    [defaults]
    ro = ["~/.cache/uv"]

    ["~/src/myproject"]

That's it:

.. code-block:: console

    cd ~/src/myproject
    python -c "open('/home/me/.ssh/id_rsa')"
    FileNotFoundError: [Errno 2] No such file or directory: '/home/me/.ssh/id_rsa'

To undo, recreate the venv (``uv venv``).

List the projects
-----------------

``venvcage list`` shows the projects in the config file, and whether their
venv still has the launcher:

.. code-block:: console

    venvcage list
    ~/src/myproject     caged
    ~/src/otherproject  NOT caged
    ~/src/oldproject    missing

Shell completion
----------------

``venvcage completion bash`` prints the bash completion. With ``--install``
it writes it where bash finds it on its own:

.. code-block:: console

    venvcage completion bash --install
    wrote /home/me/.local/share/bash-completion/completions/venvcage
