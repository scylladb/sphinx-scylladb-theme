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

.. _docs-pr-audit:

Audit pull requests
-------------------

The **Docs / Audit PR dependencies** workflow runs ``make -C docs audit`` on every pull request that changes the docs.
It fails while ``uv.lock`` contains a package with a known vulnerability, or does not match ``pyproject.toml``.
It is separate from **Docs / Build PR**, so a failed audit does not hide the result of the documentation build.

To enable the workflow:

#. Copy the ``audit`` target from the theme's `docs/Makefile <https://github.com/scylladb/sphinx-scylladb-theme/blob/master/docs/Makefile>`_
   into your project's ``docs/Makefile``. Without it, the workflow fails on every pull request.
#. Run ``make -C docs audit`` and fix any findings.
#. Copy `docs-pr-audit.yaml <https://github.com/scylladb/sphinx-scylladb-theme/blob/master/.github/workflows/docs-pr-audit.yaml>`_
   into ``.github/workflows/`` and adjust the default branch, Python version, and docs paths.

Fix a failed audit
------------------

A new advisory can make the audit fail on pull requests that do not change any dependency.
The job summary lists the affected packages and the versions that fix them.
If it shows a network error instead, re-run the check.

#. Update the dependencies in a separate pull request, either by running the **Docs / Update dependencies** workflow or
   locally:

   .. code-block:: console

      make -C docs update
      make -C docs audit

#. After that pull request is merged, update the branches of the pull requests that failed.
   Re-running the failed check does not pick up the fix, because it audits the same commit again.

If you cannot update yet, for example because the fixed version was uploaded less than seven days ago, or if the advisory
does not affect documentation builds, ignore it by ID in the ``pyproject.toml`` file that manages your docs:

.. code-block:: toml

   [tool.uv.audit]
   ignore = ["GHSA-xxxx-xxxx-xxxx"]

Remove the entry once the fixed version is in ``uv.lock``.
