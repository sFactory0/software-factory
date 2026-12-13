"""Errors shared by the OpenShell launch and output parsing modules."""

from __future__ import annotations


class OpenShellError(ValueError):
    """A refused or failed OpenShell launch, with a message safe to show the operator."""


class OpenShellCancelled(RuntimeError):
    """The operator cancelled this tracked launch; cleanup is handled by the cancel service."""
