"""Live tests against the real services (run with: pytest -m live).

Announcements change daily, so these check structure, not specific ids or counts.
"""

import os
import re

import pytest

from korea_rnd_grants_mcp import server as S

pytestmark = pytest.mark.live


def test_open_list_is_complete_and_nonempty():
    S._CACHE.clear()
    rows, warn, _ = S._iris_rows("open", 30)
    assert warn == ""
    assert rows, "IRIS lists no open calls at all: the endpoint or its format has probably changed"


def test_closed_archive_is_large_and_capped():
    S._CACHE.clear()
    rows, warn, info = S._iris_rows("closed", 2)
    assert warn == "" and len(rows) == 20
    assert re.search(r"most recent 20 of \d{4,}", info)


def test_detail_of_a_current_call_has_fields():
    out = S.search_announcements(status="open", limit=100)
    ids = re.findall(r"id=(\d+)", out)
    assert ids
    d = S.announcement_detail(ids[0], max_chars=500)
    assert "공고명:" in d and "URL:" in d
    assert not re.search(r"\(0\d{8,10}\)", d)  # contact phone numbers are not echoed
    assert "고객센터" not in d and "상담챗봇" not in d  # body stops before the site footer


def test_unknown_id_is_not_found_not_error():
    assert "no public announcement page" in S.announcement_detail("000000")


@pytest.mark.skipif(not os.environ.get("DATA_GO_KR_KEY"), reason="DATA_GO_KR_KEY not set")
def test_msit_feed_pages_of_ten():
    out = S.msit_announcements(1, 2)
    m = re.search(r"(\d+) shown of (\d+) read \(pages 1\.\.2, 10 per page; feed total (\d+)\)", out)
    assert m and int(m.group(2)) == 20 and int(m.group(3)) > 1000
