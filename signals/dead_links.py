"""Dead-link detection from captured network events (Layer 3). Pure
measurement over episode.steps[].network_events (recorder/network_capture.py) --
no Playwright, no file I/O, no LLM, no subjective judgement.

Added for the PETs-comparison pilot's "Dead Ends" pattern (see
PLAN_PETS_COMPARISON.md): a 4xx/5xx response to a page's own main-frame
navigation is the objective, reproducible half of that pattern.
signals/path_deviation.py ALREADY computes the other, structural half
("redirect": an unattributed navigation; "dead_end": zero interactive
elements on the resulting page) from the exact same step sequence -- this
module does not duplicate that, it adds the one signal path_deviation.py
has no way to see at all (an HTTP status code), to be read ALONGSIDE it,
not instead of it.

Deliberately scoped to resource_type=="Document" (the CDP Network domain's
own type for a main-frame/subframe navigation, see
recorder/network_capture.py) -- an XHR/Fetch 4xx (e.g. a background
analytics call failing) is not a user-facing "dead end" in the PETs
taxonomy's own sense ("the user ... clicks the relevant links ... but the
links ... return error pages"); only a navigation result is.
"""

from typing import Dict, List

_DEAD_LINK_RESOURCE_TYPE = "Document"


def compute_dead_links(steps: List[Dict]) -> List[Dict]:
    """Returns one entry per navigation-type network event whose response
    status was >= 400, across every step. A status of None (the response
    never arrived before this step's events were drained -- see
    recorder/network_capture.py's own docstring on this) is never treated
    as an error: an honest "not yet known", not a 4xx/5xx."""
    events: List[Dict] = []
    for step in steps:
        for event in step.get("network_events") or []:
            status = event.get("status")
            if event.get("resource_type") != _DEAD_LINK_RESOURCE_TYPE:
                continue
            if status is None or status < 400:
                continue
            events.append({
                "step_id": step["step_id"],
                "url_redacted": event.get("url_redacted", ""),
                "status": status,
                "method": event.get("method", ""),
            })
    return events
