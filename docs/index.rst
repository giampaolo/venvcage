venvcage
========

Transparent filesystem sandboxing for Python virtual environments on Linux.

A Python dependency runs as you. The day one of them turns malicious (a
hijacked release, a typosquat) it can read your SSH and GPG keys, your browser
cookies, your other repos. venvcage doesn't try to detect that. It runs the
project's virtualenv inside a `bubblewrap`_ sandbox, where the code can only
see the project directory.

.. toctree::
   :maxdepth: 2

   install
   usage
   configuration
   recipes
   security
   internals
   alternatives

.. _bubblewrap: https://github.com/containers/bubblewrap
