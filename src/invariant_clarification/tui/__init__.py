"""Textual client for the duplicate-removal clarification flow."""
# flake8: noqa: WPS410, WPS412

from invariant_clarification.tui.app import DuplicateRemovalApp
from invariant_clarification.tui.client import (
    InProcessVerificationClient,
    McpVerificationClient,
    VerificationClient,
)

__all__ = (
    'DuplicateRemovalApp',
    'InProcessVerificationClient',
    'McpVerificationClient',
    'VerificationClient',
)
