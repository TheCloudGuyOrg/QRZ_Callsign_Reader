from callsign_reader.presend import confirm_send, format_summary, summarize


def test_summarize_totals():
    s = summarize([("a", 90), ("b", 150)])
    assert s.clip_count == 2
    assert s.total_minutes == 4.0
    assert s.estimated_cost == 0.04


def test_format_mentions_counts_and_cost():
    text = format_summary(summarize([("a", 600)]))
    assert "1 recording" in text and "10.0 minutes" in text and "$0.10" in text


def test_confirm_only_on_explicit_yes():
    s = summarize([("a", 60)])
    assert confirm_send(s, lambda p: "y")
    assert confirm_send(s, lambda p: " YES ")
    for ans in ("", "n", "maybe", "yep"):
        assert not confirm_send(s, lambda p, a=ans: a)


def test_empty_skips_prompt():
    def boom(p):
        raise AssertionError("prompted")

    assert confirm_send(summarize([]), boom) is False
