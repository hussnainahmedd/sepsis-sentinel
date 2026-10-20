"""OCR text parsing — the confusion-tolerant, never-inventing layer."""
from camera_agent import parsing


def test_int_with_confusables():
    r = parsing.parse_group("int", "heart_rate", "1O2")
    assert r is not None and r.values == {"heart_rate": 102.0}


def test_int_plain():
    r = parsing.parse_group("int", "spo2", "93")
    assert r is not None and r.values == {"spo2": 93.0}


def test_missing_text_variants():
    for text in ("--", "—", "", "  ", "...", "- -"):
        assert parsing.is_missing_text(text)
    assert not parsing.is_missing_text("93")


def test_bp_slash_and_pipe():
    for text in ("99/61", "99|61", "99 / 61"):
        r = parsing.parse_group("bp", "blood_pressure", text)
        assert r is not None
        assert r.values == {"systolic_bp": 99.0, "diastolic_bp": 61.0}


def test_bp_positional_fallback():
    r = parsing.parse_group("bp", "blood_pressure", "118 76")
    assert r is not None and r.values["systolic_bp"] == 118.0


def test_map_anchored_in_unit_line():
    r = parsing.parse_group("map", "map", "MMHG · MAP 74")
    assert r is not None
    assert r.values == {"mean_arterial_pressure": 74.0}


def test_decimal_comma_and_point():
    for text in ("39.1", "39,1"):
        r = parsing.parse_group("decimal", "temperature", text)
        assert r is not None and r.values == {"temperature": 39.1}


def test_garbage_returns_none_not_a_guess():
    assert parsing.parse_group("int", "heart_rate", "abc") is None
    assert parsing.parse_group("int", "heart_rate", "") is None
    assert parsing.parse_group("bp", "blood_pressure", "12") is None


def test_no_rescaling_tricks():
    # "372" must stay 372 (validation will reject it) — the parser
    # never "helpfully" divides or truncates.
    r = parsing.parse_group("int", "heart_rate", "372")
    assert r is not None and r.values == {"heart_rate": 372.0}
