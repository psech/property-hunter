"""Per-site adapters. Each turns a configured Source into Listings."""

from __future__ import annotations

from typing import Callable

from hunter.config import Source
from hunter.extract import Extractor
from hunter.models import Listing
from hunter.sources.web import Fetcher

Adapter = Callable[[Source, Fetcher, Extractor], list[Listing]]


def get_adapter(name: str) -> Adapter:
    from hunter.adapters import agentpoint, boxdice, eagle, epl, eview, generic, highland, houzez, pulse, pushcreative, raywhite, rex, sanders, theagency

    adapters: dict[str, Adapter] = {
        "agentpoint": agentpoint.collect,
        "boxdice": boxdice.collect,
        "eagle": eagle.collect,
        "epl": epl.collect,
        "eview": eview.collect,
        "generic": generic.collect,
        "highland": highland.collect,
        "houzez": houzez.collect,
        "pulse": pulse.collect,
        "pushcreative": pushcreative.collect,
        "raywhite": raywhite.collect,
        "rex": rex.collect,
        "sanders": sanders.collect,
        "theagency": theagency.collect,
    }
    if name not in adapters:
        raise KeyError(f"Unknown adapter {name!r}; known: {', '.join(sorted(adapters))}")
    return adapters[name]
