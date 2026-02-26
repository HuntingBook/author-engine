from __future__ import annotations

"""ML Book orchestrator package."""

# RQ's import resolver expects `app.jobs` to be an attribute on package `app`.
# Expose the submodule explicitly so queued callables resolve reliably.
from . import jobs as jobs  # noqa: F401
