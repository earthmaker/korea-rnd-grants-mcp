"""Offline tests: the IRIS and data.go.kr calls are replaced by fakes."""

import datetime
import json
import pathlib

import pytest

from korea_rnd_grants_mcp import server as S

FIX = pathlib.Path(__file__).parent / "fixtures"
TODAY = datetime.date(2099, 1, 10)


def row(aid, title, end="2099.01.20", start="2099.01.01", ministry="과학기술정보통신부",
        agency="한국연구재단", posted="2099-01-01", call="자유공모", no="XX_1"):
    return {"ancmId": aid, "ancmTl": title, "rcveEndDe": end, "rcveStrDe": start,
            "blngGovdSeNm": ministry, "sorgnNm": agency, "ancmDe": posted,
            "pbofrTpSeNmLst": call, "ancmNo": no}


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    S._CACHE.clear()
    monkeypatch.setattr(S, "_today", lambda: TODAY)
    monkeypatch.setattr(S, "PAGE_PAUSE", 0)
    yield
    S._CACHE.clear()


def fake_pages(monkeypatch, pages, total=None, fail_at=None, empty_from=None):
    """pages: list of row lists (page 1, page 2, ...)."""
    total = sum(len(p) for p in pages) if total is None else total
    calls = []

    def f(code, page):
        calls.append((code, page))
        if fail_at and page >= fail_at:
            raise RuntimeError("injected 500")
        rows = pages[page - 1] if page <= len(pages) else []
        if empty_from and page >= empty_from:
            rows = []
        return {"paginationInfo": {"totalRecordCount": total, "totalPageCount": len(pages)},
                "listBsnsAncmBtinSitu": rows}

    monkeypatch.setattr(S, "_iris_page", f)
    return calls


# ---- list collection and completeness ------------------------------------------------
def test_complete_list_is_cached(monkeypatch):
    calls = fake_pages(monkeypatch, [[row("1", "a")], [row("2", "b")]])
    rows, warn, info = S._iris_rows("open", 15)
    assert len(rows) == 2 and warn == "" and info == ""
    S._iris_rows("open", 15)
    assert len(calls) == 2  # second call served from cache


@pytest.mark.parametrize("mode", ["raise", "empty"])
def test_partial_list_warns_and_is_not_cached(monkeypatch, mode):
    kw = {"fail_at": 2} if mode == "raise" else {"empty_from": 2}
    fake_pages(monkeypatch, [[row("1", "a")], [row("2", "b")]], **kw)
    rows, warn, _ = S._iris_rows("open", 15)
    assert len(rows) == 1
    assert "INCOMPLETE" in warn and "2" in warn
    assert not S._CACHE


def test_missing_total_is_flagged(monkeypatch):
    def f(code, page):
        return {"paginationInfo": {"totalPageCount": 1}, "listBsnsAncmBtinSitu": [row("1", "a")]}
    monkeypatch.setattr(S, "_iris_page", f)
    _, warn, _ = S._iris_rows("open", 15)
    assert "completeness cannot be checked" in warn


def test_empty_page_under_page_cap_is_caught(monkeypatch):
    pages = [[row(f"{p}{i}", "t") for i in range(10)] for p in range(1, 6)]
    fake_pages(monkeypatch, pages, total=50, empty_from=2)
    rows, warn, _ = S._iris_rows("closed", 3)
    assert len(rows) == 10 and "should hold 30" in warn and "INCOMPLETE" in warn
    assert not S._CACHE


def test_repeated_ids_are_flagged_and_removed(monkeypatch):
    fake_pages(monkeypatch, [[row("1", "a"), row("2", "b")], [row("2", "b"), row("3", "c")]], total=4)
    rows, warn, _ = S._iris_rows("open", 15)
    assert [r["ancmId"] for r in rows] == ["1", "2", "3"]
    assert "appeared twice" in warn and not S._CACHE


def test_page_cap_is_info_not_warning(monkeypatch):
    pages = [[row(f"{p}-{i}", "t") for i in range(10)] for p in range(1, 8)]
    fake_pages(monkeypatch, pages, total=19000)
    rows, warn, info = S._iris_rows("closed", 3)
    assert len(rows) == 30 and warn == ""
    assert "most recent 30 of 19000" in info


def test_whole_list_failure_raises_no_verdict(monkeypatch):
    def f(code, page):
        raise RuntimeError("down")
    monkeypatch.setattr(S, "_iris_page", f)
    with pytest.raises(RuntimeError, match="No verdict"):
        S.search_announcements()
    with pytest.raises(RuntimeError, match="No verdict"):
        S.iris_raw()


# ---- search ------------------------------------------------------------------
def test_search_any_all_and_order(monkeypatch):
    fake_pages(monkeypatch, [[
        row("1", "바이오 의료 인공지능 사업", end="2099.01.30"),
        row("2", "바이오 소재 사업", end="2099.01.12"),
        row("3", "반도체 장비 사업", end="2099.01.11"),
    ]])
    out = S.search_announcements("바이오 인공지능")
    assert "id=3" not in out
    assert out.index("id=2") < out.index("id=1")  # soonest deadline first
    out = S.search_announcements("바이오 인공지능", order="relevance")
    assert out.index("id=1") < out.index("id=2")
    out = S.search_announcements("바이오 인공지능", match="all")
    assert "id=1" in out and "id=2" not in out


def test_search_is_case_insensitive_and_covers_agency(monkeypatch):
    fake_pages(monkeypatch, [[row("1", "AX 실증", agency="한국산업기술기획평가원"),
                              row("2", "기타", agency="한국연구재단")]])
    assert "id=1" in S.search_announcements("ax")
    assert "id=2" in S.search_announcements("연구재단")


def test_within_days_and_ministry(monkeypatch):
    fake_pages(monkeypatch, [[
        row("1", "a", end="2099.01.12"),
        row("2", "b", end="2099.01.30"),
        row("3", "c", end="2099.01.05"),          # already past
        row("4", "d", end="2099.01.11", ministry="보건복지부"),
    ]])
    out = S.search_announcements(within_days=7)
    assert "id=1" in out and "id=4" in out and "id=2" not in out and "id=3" not in out
    out = S.search_announcements(ministry="보건")
    assert "id=4" in out and "id=1" not in out


def test_dday_text():
    assert S._dday_txt(3) == "D-3"
    assert S._dday_txt(0) == "D-day"
    assert S._dday_txt(-5) == "closed 5d ago"
    assert "D--" not in S._dday_txt(-1)


def test_closed_sorted_by_posting_and_shows_date(monkeypatch):
    fake_pages(monkeypatch, [[row("1", "a", posted="2098-05-01", end="2098.06.01"),
                              row("2", "b", posted="2098-09-01", end="2098.10.01")]])
    out = S.search_announcements(status="closed")
    assert out.index("id=2") < out.index("id=1")
    assert "[2098-09-01]" in out


def test_test_announcements_dropped_and_reported(monkeypatch):
    fake_pages(monkeypatch, [[row("9", "TEST"), row("1", "실제 사업")]])
    out = S.search_announcements()
    assert "id=1" in out
    assert "Dropped 1 placeholder" in out and "id=9" in out
    assert "\n[D" not in out.split("Dropped")[1].split("\n\n", 1)[0]


@pytest.mark.parametrize("title", ["TEST", "test 2", "테스트", "[TEST] 신규사업", "(테스트) 사업", "시험 공고"])
def test_is_test_true(title):
    assert S.is_test_announcement(title)


@pytest.mark.parametrize("title", ["2027년 시험평가 기반구축", "테스트베드 구축사업", "TEST-BED 실증", "AI 시험인증 지원"])
def test_is_test_false(title):
    assert not S.is_test_announcement(title)


@pytest.mark.parametrize("kw", [{"status": "x"}, {"match": "x"}, {"order": "x"}, {"limit": 0},
                                {"within_days": -1}, {"max_pages": -1},
                                {"status": "closed", "within_days": 7}])
def test_bad_arguments(kw):
    out = S.search_announcements(**kw)
    assert "must" in out


def test_closed_relevance_breaks_ties_by_newest(monkeypatch):
    fake_pages(monkeypatch, [[row("1", "바이오", posted="2098-01-01", end="2098.02.01"),
                              row("2", "바이오", posted="2098-06-01", end="2098.07.01")]])
    out = S.search_announcements("바이오", status="closed", order="relevance")
    assert out.index("id=2") < out.index("id=1") and "newest posting" in out


def test_max_pages_is_capped(monkeypatch):
    calls = fake_pages(monkeypatch, [[row(f"{p}-{i}", "t") for i in range(10)] for p in range(1, 80)],
                       total=790)
    S.search_announcements(status="closed", max_pages=999)
    assert max(p for _, p in calls) == S.MAX_PAGES["closed"]


def test_upcoming_deadlines_zero_means_no_filter(monkeypatch):
    fake_pages(monkeypatch, [[row("1", "a", end="2099.03.01")]])
    assert "id=1" in S.upcoming_deadlines(0)
    assert "id=1" not in S.upcoming_deadlines(7)
    assert "must" in S.upcoming_deadlines(-1)


# ---- detail ------------------------------------------------------------------
def test_parse_detail_fields_body_attachments():
    d = S.parse_detail((FIX / "view_synthetic.html").read_text(encoding="utf-8"))
    keys = [k for k, _ in d["fields"]]
    assert "공고명" in keys and "접수기간" in keys
    assert not any("담당자" in k or "연락처" in k for k in keys)
    assert dict(d["fields"])["공고명"] == "2099년도 예시 연구&개발 사업 신규과제 공모"
    assert dict(d["fields"])["접수기간"] == "2099-01-01 ~ 2099-01-31"
    assert "예시 과제 (10개월) | 80백만원" in d["body"]
    assert "과제명 | 연구비" in d["body"]
    assert "not text" not in d["body"] and "<div" not in d["body"]
    assert d["attachments"] == [("[공고문] 예시 공고문.hwpx", 84668), ("붙임 양식.zip", 2097152)]


def test_parse_detail_without_attachments_stops_before_buttons():
    page = (FIX / "view_synthetic.html").read_text(encoding="utf-8")
    cut = page[: page.index('<div class="add_file_list">')]
    cut += '<div id="fileControl"></div></div><!--//tstyle_view--><div class="btn_area">목록 고객센터</div>'
    d = S.parse_detail(cut)
    assert d["attachments"] == []
    assert "2. 신청자격" in d["body"] and "고객센터" not in d["body"]


def test_mask_contacts():
    t = "문의처 : 사업담당자(042-612-8481, 8487) ☎ 02-6009-3934 / 0428697786 / hong@x.kr / 콜센터 1877-2041"
    m = S.mask_contacts(t)
    assert "8481" not in m and "3934" not in m and "0428697786" not in m and "hong@x.kr" not in m
    assert "1877-2041" in m  # public help line, not a person
    assert S.mask_contacts("2026-12-11 ~ 2026-12-17, 80백만원, NR_2026_096") == "2026-12-11 ~ 2026-12-17, 80백만원, NR_2026_096"


def test_parse_detail_field_rules():
    page = (FIX / "view_synthetic.html").read_text(encoding="utf-8")
    page = page.replace('<li class="write col-md-6"><strong>공고번호</strong>',
                        '<li class="write col-md-6"><strong>문의처</strong><span>02-123-4567</span></li>'
                        '<li class="write col-md-6"><strong>접수 개시 여부</strong><span><p>개시</p>※ 미개시면 연락</span></li>'
                        '<li class="write col-md-6"><strong>공고번호</strong>')
    page = page.replace("2099-01-01 ~ 2099-01-31</span>", "<span>2099-01-01</span> ~ <span>2099-01-31</span></span>")
    d = S.parse_detail(page)
    f = dict(d["fields"])
    assert "문의처" not in f
    assert f["접수 개시 여부"] == "개시"
    assert f["접수기간"] == "2099-01-01 ~ 2099-01-31"


def test_unparsed_attachment_is_reported():
    page = (FIX / "view_synthetic.html").read_text(encoding="utf-8")
    page = page.replace("'붙임 양식.zip' ,'2097152'", "'붙임'양식.zip' ,'2097152'")
    assert S.parse_detail(page)["unparsed_attachments"] == 1


def test_parse_detail_front_page_is_none():
    assert S.parse_detail("<html><title>IRIS</title><body>main</body></html>") is None


class Resp:
    def __init__(self, text="", status=200, js=None, url="https://www.iris.go.kr/x", history=()):
        self.text, self.status_code, self._js = text, status, js
        self.url, self.history = url, list(history)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if self._js is None:
            raise ValueError("no json")
        return self._js


class Sess:
    def __init__(self, resp):
        self.resp = resp

    def post(self, *a, **k):
        if isinstance(self.resp, Exception):
            raise self.resp
        return self.resp


def test_detail_found_not_found_and_failure(monkeypatch):
    page = (FIX / "view_synthetic.html").read_text(encoding="utf-8")
    monkeypatch.setattr(S, "_sess", lambda: Sess(Resp(page)))
    out = S.announcement_detail("123", max_chars=20)
    assert "Attachments (2)" in out and "2.0 MB" in out and "truncated" in out
    assert "0000000000" not in out
    # an unknown id: IRIS redirects to its front page
    front = Resp('<html><div id="main">front</div></html>', url="https://www.iris.go.kr/main.do?lic=x",
                 history=[Resp(status=302)])
    monkeypatch.setattr(S, "_sess", lambda: Sess(front))
    assert "no public announcement page" in S.announcement_detail("999")
    # any other page without the announcement frame is no verdict, not "not found"
    for other in ('<h3 class="title_h1">사업공고</h3><div>new layout</div>', "<html>maintenance</html>"):
        monkeypatch.setattr(S, "_sess", lambda o=other: Sess(Resp(o)))
        with pytest.raises(RuntimeError, match="No verdict.*layout"):
            S.announcement_detail("123")
    # frame present, fields gone
    monkeypatch.setattr(S, "_sess", lambda: Sess(Resp('<div class="tstyle_view"><ul></ul></div>')))
    with pytest.raises(RuntimeError, match="no fields"):
        S.announcement_detail("123")
    assert "must" in S.announcement_detail("123", max_chars=-1)
    monkeypatch.setattr(S, "_sess", lambda: Sess(RuntimeError("timeout")))
    with pytest.raises(RuntimeError, match="No verdict"):
        S.announcement_detail("123")
    assert "numeric" in S.announcement_detail("12a")


# ---- data.go.kr --------------------------------------------------------------
def msit_body(items, total=4000, rc="00"):
    return {"response": [{"header": {"resultCode": rc, "resultMsg": "OK"}},
                         {"body": {"totalCount": total, "items": [{"item": i} for i in items]}}]}


def test_msit_without_key_says_off(monkeypatch):
    monkeypatch.delenv("DATA_GO_KR_KEY", raising=False)
    assert S.msit_announcements().startswith("msit_announcements is off")


def test_key_never_reaches_output(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "SECRET123abc%2B")  # URL-encoded form from the portal
    assert S._datago_key() == "SECRET123abc+"

    def boom(url, params, **k):
        raise S.requests.ConnectionError(f"Max retries with url: /x?serviceKey=SECRET123abc%252B&pageNo=1 "
                                         f"and SECRET123abc+ and SECRET123abc%2B")
    monkeypatch.setattr(S.requests, "get", boom)
    with pytest.raises(RuntimeError) as ei:
        S.msit_announcements()
    assert "SECRET" not in str(ei.value) and "No verdict" in str(ei.value)


def test_msit_403_reason(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    env = {"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
                                                        "returnReasonCode": "30"}}}
    monkeypatch.setattr(S.requests, "get", lambda *a, **k: Resp("x", 403, env))
    with pytest.raises(RuntimeError, match="SERVICE_KEY_IS_NOT_REGISTERED_ERROR"):
        S.msit_announcements()


def test_msit_partial_and_filter(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")

    def get(url, params, **k):
        p = params["pageNo"]
        if p >= 3:
            return Resp("{}", 200, msit_body([]))
        return Resp("{}", 200, msit_body([{"subject": f"AI 공고 {p}", "pressDt": "2099-01-01"},
                                          {"subject": f"기타 {p}", "pressDt": "2099-01-01"}]))
    monkeypatch.setattr(S.requests, "get", get)
    out = S.msit_announcements(1, 5, "ai")
    assert out.startswith("WARNING (partial)")
    assert "pages 1..2" in out and "2 shown of 4 read" in out
    assert "기타" not in out


def test_iris_raw_cut_is_stated(monkeypatch):
    big = {"paginationInfo": {}, "listBsnsAncmBtinSitu": [row(str(i), "가" * 300) for i in range(100)]}
    monkeypatch.setattr(S, "_iris_page", lambda c, p: big)
    out = S.iris_raw()
    assert out.startswith("WARNING")
    small = {"paginationInfo": {}, "listBsnsAncmBtinSitu": [row("1", "a")]}
    monkeypatch.setattr(S, "_iris_page", lambda c, p: small)
    json.loads(S.iris_raw())
    assert "must" in S.iris_raw(status="x")


# ---- failure modes added after external review ----------------------------------------
def test_empty_first_page_is_no_verdict(monkeypatch):
    calls = fake_pages(monkeypatch, [[], [row("2", "b")]], total=25)
    with pytest.raises(RuntimeError, match="No verdict.*page 1 came back empty"):
        S.search_announcements()
    assert calls == [("ancmIng", 1)]  # stopped at once
    assert not S._CACHE


def test_page_count_follows_record_count(monkeypatch):
    pages = [[row(f"{p}-{i}", "t") for i in range(10)] for p in range(1, 4)]
    calls = []

    def f(code, page):
        calls.append(page)
        return {"paginationInfo": {"totalRecordCount": 30, "totalPageCount": 1},  # understated
                "listBsnsAncmBtinSitu": pages[page - 1]}
    monkeypatch.setattr(S, "_iris_page", f)
    rows, warn, _ = S._iris_rows("open", 15)
    assert len(rows) == 30 and warn == "" and calls == [1, 2, 3]


def test_expired_session_is_renewed_once(monkeypatch):
    seen = []

    def once(code, page):
        seen.append(S._session)
        if len(seen) == 1:
            raise RuntimeError("IRIS returned non-JSON")
        return {"paginationInfo": {"totalRecordCount": 0}, "listBsnsAncmBtinSitu": []}
    monkeypatch.setattr(S, "_iris_page_once", once)
    S._session = object()
    assert S._iris_page("ancmIng", 1)["paginationInfo"]["totalRecordCount"] == 0
    assert seen[1] is None  # the old session was dropped before the retry


def test_repeated_ids_flagged_even_when_incomplete(monkeypatch):
    fake_pages(monkeypatch, [[row("1", "a"), row("1", "a")]], total=5)
    rows, warn, info = S._iris_rows("open", 15)
    assert "INCOMPLETE" in warn and "appeared twice" in warn and info == ""
    assert len(rows) == 1


def test_missing_id_does_not_become_none(monkeypatch):
    g = S._norm({"ancmId": None, "ancmTl": "x"})
    assert g["id"] == "" and "None" not in g["url"]


def test_open_sort_puts_passed_deadlines_last(monkeypatch):
    fake_pages(monkeypatch, [[row("1", "a", end="2099.01.05"), row("2", "b", end="2099.01.20")]])
    out = S.search_announcements()
    assert out.index("id=2") < out.index("id=1")


@pytest.mark.parametrize("t", ["(02) 123-4567", "(02)1234-5678", "0505-123-4567", "031.123.4567",
                               "010 1234 5678", "tel:02-123-4567"])
def test_phone_forms_are_masked(t):
    assert S.mask_contacts(t).count("[phone]") == 1


def test_email_masked_before_phone():
    m = S.mask_contacts("kim01012345678@iris.kr")
    assert m == "[e-mail]"
    assert S.mask_contacts("사업번호 RS-2099-00123456") == "사업번호 RS-2099-00123456"


def test_text_handles_unclosed_rows():
    t = S._text("<table><tr><td>a</td><td>b</td><tr><td>c</td><td>d</td></table>")
    assert t.splitlines() == ["a | b", "c | d"]


def test_body_ends_at_comment_marker():
    page = (FIX / "view_synthetic.html").read_text(encoding="utf-8")
    cut = page[: page.index('<div class="add_file_list">')] + "끝<!--//tstyle_view--><p>footer</p>"
    d = S.parse_detail(cut)
    assert d["body"].endswith("끝") and "footer" not in d["body"]


def test_msit_empty_first_page_is_no_verdict(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    monkeypatch.setattr(S.requests, "get", lambda *a, **k: Resp("{}", 200, msit_body([], total=4000)))
    with pytest.raises(RuntimeError, match="No verdict.*empty"):
        S.msit_announcements()


def test_msit_end_of_feed_is_not_a_warning(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")

    def get(url, params, **k):
        return Resp("{}", 200, msit_body([{"subject": "x"}] if params["pageNo"] == 1 else [], total=1))
    monkeypatch.setattr(S.requests, "get", get)
    out = S.msit_announcements(1, 3)
    assert "WARNING" not in out and "1 shown of 1 read" in out


def test_msit_missing_result_code_is_no_verdict(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    monkeypatch.setattr(S.requests, "get", lambda *a, **k: Resp("{}", 200, msit_body([{"subject": "x"}], rc="")))
    with pytest.raises(RuntimeError, match="No verdict.*resultCode"):
        S.msit_announcements()


def test_msit_masks_contacts_in_rows(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "k")
    monkeypatch.setattr(S.requests, "get", lambda *a, **k: Resp(
        "{}", 200, msit_body([{"subject": "문의 02-123-4567", "deptName": "a@b.kr"}], total=1)))
    out = S.msit_announcements()
    assert "4567" not in out and "a@b.kr" not in out


def test_raw_key_forms_are_redacted(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "AbC%2Bx%2F")
    text = "AbC%2Bx%2F AbC+x/ abc AbC%2bx%2f AbC%252Bx%252F serviceKey=zzz"
    out = S._redact_key(text)
    assert "AbC" not in out and "zzz" not in out


def test_source_status_redacts(monkeypatch):
    monkeypatch.setenv("DATA_GO_KR_KEY", "SECRETKEY")
    monkeypatch.setattr(S, "_iris_page", lambda c, p: {"paginationInfo": {"totalRecordCount": 1}})
    monkeypatch.setattr(S.requests, "get", lambda *a, **k: Resp(
        "{}", 200, {"response": [{"header": {"resultCode": "99", "resultMsg": "bad SECRETKEY"}}, {"body": {}}]}))
    out = S.source_status()
    assert "resultCode=99" in out and "SECRETKEY" not in out
