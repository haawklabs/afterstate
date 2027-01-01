# SPDX-FileCopyrightText: 2026 The Afterstate authors
# SPDX-License-Identifier: Apache-2.0

"""Evaluate supplied lifecycle evidence with a trusted local Afterstate binary."""

from ._client import AuditError, Client

__all__ = ["AuditError", "Client"]
