"""Connector layer for the Economist Hub."""

from .base import HttpClient, load_json_file  # noqa: F401

__all__ = ["HttpClient", "load_json_file"]
