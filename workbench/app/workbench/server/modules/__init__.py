"""Workbench module adapters (contract `motioncheck.workbench-module-review/1`, contracts/MODULE_ADAPTERS.md).

Drop-in package for `workbench/server/modules/`. The adapter layer is stdlib only; the modules (AutoScan, ECAD,
Printability) run as they are, pinned, in subprocesses under the explicitly configured CAD interpreter. Routes call the
plain functions in `api`.
"""
from .base import REVIEW_SCHEMA, Config, ModuleError, ModuleSpec, runtime_identity, source_digest  # noqa: F401

__all__ = ["REVIEW_SCHEMA", "Config", "ModuleError", "ModuleSpec", "runtime_identity", "source_digest"]
