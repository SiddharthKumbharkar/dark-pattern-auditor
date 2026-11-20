from signals.dead_links import compute_dead_links


def _event(resource_type="Document", status=200, method="GET", url="https://example.com/page"):
    return {"resource_type": resource_type, "status": status, "method": method, "url_redacted": url}


def _step(step_id, events):
    return {"step_id": step_id, "network_events": events}


def test_document_4xx_is_a_dead_link():
    steps = [_step(1, [_event(status=404)])]
    events = compute_dead_links(steps)
    assert len(events) == 1
    assert events[0] == {"step_id": 1, "url_redacted": "https://example.com/page", "status": 404, "method": "GET"}


def test_document_5xx_is_a_dead_link():
    steps = [_step(1, [_event(status=503)])]
    assert len(compute_dead_links(steps)) == 1


def test_document_2xx_is_not_a_dead_link():
    steps = [_step(1, [_event(status=200)])]
    assert compute_dead_links(steps) == []


def test_document_3xx_is_not_a_dead_link():
    # a redirect status itself isn't a dead end -- signals/path_deviation.py
    # already covers unattributed-navigation redirects structurally.
    steps = [_step(1, [_event(status=302)])]
    assert compute_dead_links(steps) == []


def test_null_status_is_never_treated_as_an_error():
    steps = [_step(1, [_event(status=None)])]
    assert compute_dead_links(steps) == []


def test_non_document_resource_type_4xx_is_ignored():
    steps = [_step(1, [_event(resource_type="XHR", status=404)])]
    assert compute_dead_links(steps) == []


def test_multiple_steps_and_events_all_collected():
    steps = [
        _step(1, [_event(status=200), _event(status=404, url="https://example.com/broken")]),
        _step(2, [_event(status=500, url="https://example.com/oops")]),
    ]
    events = compute_dead_links(steps)
    assert len(events) == 2
    assert {e["status"] for e in events} == {404, 500}


def test_step_with_no_network_events_key_does_not_crash():
    assert compute_dead_links([{"step_id": 1}]) == []


def test_empty_steps_list():
    assert compute_dead_links([]) == []
