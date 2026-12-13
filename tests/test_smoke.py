"""Smoke tests — confirm the test harness itself works.

Delete this file once real test modules exist.
"""


def test_harness_works():
    assert 1 + 1 == 2


def test_fixtures_available(tmp_output):
    assert tmp_output.exists()
