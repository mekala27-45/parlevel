from pathlib import Path

from scripts import check_text


def test_em_dash_is_flagged() -> None:
    assert check_text.problems_in(Path("a.md"), "one " + chr(0x2014) + " two")


def test_marketing_word_is_flagged_in_prose_only() -> None:
    assert check_text.problems_in(Path("a.md"), "a seamless flow")
    assert not check_text.problems_in(Path("a.py"), "harness = 1")


def test_repository_has_no_em_dash_or_marketing_word() -> None:
    assert check_text.main() == 0
