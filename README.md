# korea-rnd-grants-mcp

An [MCP](https://modelcontextprotocol.io) server that lets an AI assistant search Korean
government R&D funding calls (국가연구개발사업 공고). It reads the public announcement list of
[IRIS](https://www.iris.go.kr), the national R&D integrated support system, which carries calls
from every ministry, and optionally the Ministry of Science and ICT feed on
[data.go.kr](https://www.data.go.kr/data/15074634/openapi.do).

Ask things like:

- "Which calls close in the next two weeks?"
- "Is there an open call on 바이오 and 인공지능? Show the attachments of the best match."
- "Which 보건복지부 calls closed in the last two months?" (searches recent closed calls)

No login or API key is needed for IRIS.

## Install

```bash
pip install korea-rnd-grants-mcp
```

Claude Code:

```bash
claude mcp add korea-rnd-grants -- uvx korea-rnd-grants-mcp
```

Claude Desktop and other MCP clients (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "korea-rnd-grants": {
      "command": "uvx",
      "args": ["korea-rnd-grants-mcp"]
    }
  }
}
```

Optional: to enable `msit_announcements`, request access to
[dataset 15074634](https://www.data.go.kr/data/15074634/openapi.do) on data.go.kr and add
`"env": { "DATA_GO_KR_KEY": "<your key>" }` to the entry above. Either form of the key that
data.go.kr shows (Encoding or Decoding) works. The key is masked out of every message the tool returns.

## Tools

| Tool | What it does |
|---|---|
| `search_announcements` | Search IRIS calls by words in the title, agency, ministry, number and call type. `status`: `open` (default), `upcoming`, `closed`. Filters: `ministry`, `within_days`. Order by deadline or by words matched. |
| `upcoming_deadlines` | Open calls closing within N days, soonest first. |
| `announcement_detail` | One call: key fields, the announcement text (tables kept as rows) and the list of attachments with sizes. |
| `msit_announcements` | Ministry of Science and ICT announcements from data.go.kr. Needs `DATA_GO_KR_KEY`; without it the tool says it is off. |
| `source_status` | Whether each source answers right now, and how many calls IRIS lists. |
| `iris_raw` | One raw IRIS list page as JSON, for fields the other tools do not show. |

Announcement text comes back in Korean, as published. Search words are matched as plain
substrings, so use the words that appear in titles; titles mix forms, so try both `인공지능` and `AI`.

## What it will not tell you

- Eligibility. Who may apply, budget caps and consortium rules are binding only as written in
  the call document, usually the attached 공고문 or 제안요청서 (RFP). The tool lists those files;
  read them before deciding.
- The whole closed archive. IRIS keeps about 19,000 closed calls. `status="closed"` reads the
  newest 50 by default (5 pages, roughly the last three months of postings) and at most 200
  (roughly seven months), and says how many it skipped. Each page takes about four seconds, so
  the maximum takes over a minute.
- The closing hour. Deadlines are dates; the hour is in the call document.
- Contact details. Header fields that name a contact person are skipped, and phone numbers and
  e-mail addresses in the announcement text are replaced with `[phone]` and `[e-mail]`. Names that
  an agency writes into the text itself can still appear.

The announcement text is written by the announcing agency and passed to your assistant as is.
Treat it as data, not as instructions.

## Behaviour on failure

A failed lookup is reported as a failure, not as "no results":

- If IRIS cannot be reached, the tool returns an error whose message contains `No verdict`.
- If only some list pages arrive, a `WARNING ... INCOMPLETE` paragraph follows the summary line
  and states how many announcements were expected and how many arrived. The expectation comes from
  the server's own `totalRecordCount`, because an expired session or a changed page format returns
  an empty page with HTTP 200, not an error. The same check runs when the page cap is reached.
- If the list shifts while it is being read and an announcement shows up twice, that is flagged too.
- Incomplete lists are never cached. Complete ones are cached for 10 minutes.
- Agencies occasionally post placeholder calls titled `TEST`. They are dropped from results and the
  drop is reported with their ids.

## Being a good client

IRIS has no published API for announcements. This server calls the same JSON endpoint that the
public list page uses, without logging in, and only the list and announcement pages that are open to
everyone (none of them is disallowed in IRIS's `robots.txt`). It reads one page at a time with a
pause between pages, identifies itself in the `User-Agent`, and caches results. It does not
download attachments. Please keep it that way if you fork it: query on demand, not in bulk.

This project is not affiliated with IRIS, the National Research Foundation of Korea, or any ministry.

## Development

```bash
pip install -e ".[test]"
pytest              # offline tests (fakes for every network call)
pytest -m live      # real services; set DATA_GO_KR_KEY to include data.go.kr
```

## License

MIT
