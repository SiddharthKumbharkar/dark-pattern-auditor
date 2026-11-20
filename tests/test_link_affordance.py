from signals.link_affordance import compute_link_affordance


def _link(text="Privacy Rights Request", selector="#l1", color="rgb(0,0,0)", decoration="none"):
    return {"tag": "a", "text": text, "selector": selector, "color": color, "text_decoration_line": decoration}


def test_underlined_link_never_flagged_regardless_of_color():
    # the PETs taxonomy's own exclusion rule: standard underlined links
    # are never Hidden Information, even if their color is plain black.
    elements = [_link(color="rgb(0,0,0)", decoration="underline")]
    assert compute_link_affordance(1, elements) == []


def test_blue_link_with_no_underline_still_not_flagged():
    # conventional link-blue, undisguised despite no underline.
    elements = [_link(color="rgb(0,0,238)", decoration="none")]
    assert compute_link_affordance(1, elements) == []


def test_black_text_no_underline_is_disguised():
    elements = [_link(color="rgb(0,0,0)", decoration="none")]
    result = compute_link_affordance(1, elements)
    assert len(result) == 1
    assert result[0]["selector"] == "#l1"
    assert result[0]["text"] == "Privacy Rights Request"


def test_gray_text_no_underline_is_disguised():
    elements = [_link(color="rgb(100,100,100)", decoration="none")]
    assert len(compute_link_affordance(1, elements)) == 1


def test_non_anchor_elements_are_never_considered():
    elements = [{"tag": "button", "text": "Click me", "selector": "#b", "color": "rgb(0,0,0)", "text_decoration_line": "none"}]
    assert compute_link_affordance(1, elements) == []


def test_empty_text_link_is_skipped():
    elements = [_link(text="", color="rgb(0,0,0)", decoration="none")]
    assert compute_link_affordance(1, elements) == []


def test_missing_color_is_not_treated_as_a_conventional_link_color():
    elements = [_link(color="", decoration="none")]
    result = compute_link_affordance(1, elements)
    assert len(result) == 1


def test_missing_text_decoration_line_field_defaults_to_no_underline():
    # older/partial computed_styles entries may not have this key at all
    # (pre-dates the step-1 capture addition) -- must not crash, and must
    # not be treated as underlined by default.
    element = {"tag": "a", "text": "Exercise your rights", "selector": "#l2", "color": "rgb(0,0,0)"}
    result = compute_link_affordance(1, [element])
    assert len(result) == 1
    assert result[0]["text_decoration_line"] == "none"


def test_step_id_attached_to_every_entry():
    elements = [_link(color="rgb(0,0,0)", decoration="none"), _link(selector="#l2", color="rgb(10,10,10)", decoration="none")]
    result = compute_link_affordance(7, elements)
    assert all(e["step_id"] == 7 for e in result)


def test_empty_elements_list():
    assert compute_link_affordance(1, []) == []


def test_none_elements_does_not_crash():
    assert compute_link_affordance(1, None) == []
