"""The Economist Hub server package.

The terminal is a web application: a JSON API over the analytics engine and a
static front end.  Nothing here computes an economic reading of its own - every
payload is assembled by the same modules that build the printed decision
terminal, so the screen and the document can never disagree.
"""

from __future__ import annotations

__all__ = ["api", "app"]
