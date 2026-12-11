Documentation dependency updates
================================

The optional **Docs / Update dependencies** workflow updates the Python dependencies used to build your documentation.

How it works
------------

The workflow runs every Monday at 08:00 UTC and opens a pull request with the updated ``uv.lock`` after the vulnerability
audit and documentation build pass.

Updates skip PyPI files uploaded less than seven days ago.
The seven-day window gives maintainers time to detect and remove compromised releases before they are selected for an update.

Enable the workflow
-------------------

#. Copy `docs-dependencies.yaml <https://github.com/scylladb/sphinx-scylladb-theme/blob/master/.github/workflows/docs-dependencies.yaml>`_
   into ``.github/workflows/`` and adjust the Python version and docs paths.
#. Enable **Allow GitHub Actions to create and approve pull requests** in the
   repository's Actions settings.
#. Copy the ``update`` and ``audit`` targets from the theme's `docs/Makefile <https://github.com/scylladb/sphinx-scylladb-theme/blob/master/docs/Makefile>`_
   into your project's ``docs/Makefile``.

The workflow runs ``make -C docs update``, ``make -C docs audit``, and ``make -C docs test``.
An audit finding or build failure stops the run before a pull request is opened.

Run an update manually
----------------------

#. Open **Actions > Docs / Update dependencies > Run workflow** in your repository.
#. Select the repository's default branch.
#. Run the workflow.

Take an urgent release
----------------------

To take a release uploaded less than seven days ago, such as a security fix, exempt that package from the delay in
``pyproject.toml``. For example, for ``urllib3``:

.. code-block:: toml

   [tool.uv]
   exclude-newer = "7 days"
   exclude-newer-package = { urllib3 = false }

Then update the package and open a pull request with both files:

.. code-block:: console

   uv lock --upgrade-package urllib3

uv records the exemption in ``uv.lock``, so every later ``uv sync`` keeps the new version.
Do not set ``UV_EXCLUDE_NEWER=false`` instead: the lockfile it produces no longer matches ``pyproject.toml``,
so ``uv sync --locked`` rejects it and a plain ``uv sync`` resolves it again with the older version.

Once the release is older than seven days, remove the exemption and run ``uv lock``.
