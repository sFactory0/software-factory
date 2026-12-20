"""Durable execution-location and artifact-survival facts shared by runs and sessions."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class ExecutionRecoveryFields(BaseModel):
    """Compatibility defaults keep stored records without these fields loadable."""

    execution_location: Literal["host", "sandbox"] = "host"
    sandbox_id: str | None = None
    sandbox_name: str | None = None
    sandbox_profile: str | None = None
    checkout_survived: bool | None = None
    conversation_survived: bool | None = None
    artifact_path: str | None = None
    artifact_head: str | None = None
    abandoned_at: str | None = None
