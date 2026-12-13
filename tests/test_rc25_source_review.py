"""Protect archived compatibility sources while validating the active calendar."""
from hashlib import sha256
from pathlib import Path

import pytest

from tests import top1_paper_source_delta as audit


@pytest.mark.parametrize("name, original", [
    ("tests/test_compact_statistics_window.py", "3e406dcbbbbca3220daf8bc88ae81ced879bd87b6045455f043e48d995ff73db"),
    ("tests/test_compact_statistics_window_frontend.py", "7f7581f2510f533dce9c9275c2e6903afc028a08880e6b8d8cfc2a01d44dc632"),
])
def test_compact_date_review_retains_original_source(name, original):
    source = (Path(__file__).resolve().parents[1] / name).read_bytes()
    assert sha256(audit.before_compact_dates(name, source)).hexdigest() == original
    with pytest.raises(AssertionError):
        audit.before_compact_dates(name, source + b" ")
