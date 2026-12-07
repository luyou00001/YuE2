import pytest

pytest.importorskip("playwright")


def test_page_in_browser():
    import browser_check
    browser_check.run()
