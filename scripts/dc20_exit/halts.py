"""Reviewed full-session suspension notices. Never infer one from an empty feed."""

# Only the listed T session is covered, not the announcement or resumption day.
# Keep the source and PDF digest in the immutable per-stock receipt.
NOTICES = {
    ("20261222", "603360.SH"): {
        "announcement": "2026-109",
        "url": "https://static.cninfo.com.cn/finalpage/2026-12-22/1225737099.PDF#page=1",
        "pdf_sha256": "ea78de403df06e1171e3cfb2f32bfc5c368a632871f1a4c17f46da8316eacce5",
    }
}


def confirmed(side, source, client, errors):
    """Require complete, already-validated D/T tables, no T bar, auction or limit hit."""
    if side != "formal":
        return set()
    d, t = source["d"], source["t"]
    # Market.prepare populates these only after date, uniqueness and size checks.
    # Never make a second vendor request or treat an unread table as empty.
    tables = getattr(client, "_tables", {})
    result = set()
    for code in errors:
        if (t, code) not in NOTICES or code not in tables.get((d, "daily"), {}):
            continue
        if all((t, k) in tables and code not in tables[t, k]
               for k in ("daily", "stk_auction", "limit_list_d")):
            result.add(code)
    return result


def receipt(t, code):
    return dict(t=t, code=code, **NOTICES[t, code])
