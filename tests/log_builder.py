# SPDX-License-Identifier: GPL-3.0-or-later
"""Build test trees through D2's production log encoder and D1-D3 manifest writer."""

from copy import deepcopy

from hiveatoms.build import build, default_typing_policy
from hiveatoms.log import append_log
from hiveatoms.mapping import AtomsMap, Typer


def build_with_log(src, tree, *, level="none"):
    """Build ``src`` with the real D2 log layer.

    Hive-record fixtures already contain complete envelopes. A few D3 unit tests use
    deliberately small invented events, so fill only the envelope fields that the
    real encoder requires; the facts themselves still come exclusively from D2.
    """
    events = deepcopy(src.events or [])
    for event in events:
        event.setdefault("basis", max(0, event["position"] - 1))
        event.setdefault("idempotency_key", f"test:{event['position']}")
        event.setdefault("refs", [])
    amap = AtomsMap()
    typer = Typer(amap, src.policy or default_typing_policy(src.state))
    log = append_log(tree, events, lambda _event: typer, level)
    return build(src, tree, level=level, amap=amap, log=log)
