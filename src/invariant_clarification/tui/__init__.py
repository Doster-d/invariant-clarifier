"""Textual client for the duplicate-removal clarification flow."""
# flake8: noqa: WPS410, WPS412

from invariant_clarification.tui._client_calls import VerificationRejectedError
from invariant_clarification.tui.app import DuplicateRemovalApp
from invariant_clarification.tui.client import (
    McpVerificationClient,
    VerificationClient,
)

__all__ = (
    'DuplicateRemovalApp',
    'McpVerificationClient',
    'VerificationClient',
    'VerificationRejectedError',
)
