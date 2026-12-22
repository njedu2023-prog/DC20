"""Reviewed full-session suspension notices. Never infer one from an empty feed."""
import csv
from decimal import Decimal, InvalidOperation
import io
import json

from .core import SIDES, digest, require

# Only the listed T session is covered, not the announcement or resumption day.
# Keep the source and PDF digest in the immutable per-stock receipt.
NOTICES = {
    ("20261222", "603360.SH"): {
        "announcement": "2026-109",
        "url": "https://static.cninfo.com.cn/finalpage/2026-12-22/1225737099.PDF#page=1",
        "pdf_sha256": "ea78de403df06e1171e3cfb2f32bfc5c368a632871f1a4c17f46da8316eacce5",
    }
}


def _no_auction(table, code):
    if code not in table:
        return True
    # Some feeds keep a placeholder. Missing, malformed and positive volumes
    # must never be coerced to zero.
    try:
        row = table[code]
        return all(Decimal(str(row[key])).is_zero() for key in ("vol", "amount"))
    except (KeyError, TypeError, InvalidOperation):
        return False


def _supported(tables, d, t, code):
    return ((t, code) in NOTICES and code in tables.get((d, "daily"), {})
            and all((t, k) in tables and code not in tables[t, k]
                    for k in ("daily", "limit_list_d"))
            and (t, "stk_auction") in tables and _no_auction(tables[t, "stk_auction"], code))


def confirmed(side, source, client, errors):
    """Require complete, already-validated D/T tables, no T bar, auction fill or limit hit."""
    if side not in SIDES:
        return set()
    d, t = source["d"], source["t"]
    # Market.prepare populates these only after date, uniqueness and size checks.
    # Never make a second vendor request or treat an unread table as empty.
    tables = getattr(client, "_tables", {})
    return {code for code in errors if _supported(tables, d, t, code)}


def archive_proof(d, t, codes, read):
    """Cross-check issuer notices against the dated formal archive at one commit.

    For pre-open repair only. A fresh feature run is unnecessary for a roster
    whose only unresolved entries are already documented full-session halts.
    """
    tables, hashes = {}, {}
    for day, names in ((d, ("daily",)), (t, ("daily", "stk_auction", "limit_list_d"))):
        prefix = f"data/market/raw/{day[:4]}/{day}/"
        meta = json.loads(read(prefix + "_sync_meta.json"))
        require(meta["trade_date"] == meta["resolved_trade_date"] == day and
                meta["strict_dated_source"] is True and not meta["required_failures"] and
                not meta["write_failures"], "HALT_ARCHIVE_SESSION")
        for name in names:
            path = prefix + name + ".csv"
            [item] = [f for f in meta["files"] if f["name"] == name]
            require(item["dated_path"] == path and item["source_trade_date"] == day and
                    item["success"] is True and item["date_scoped"] is True, "HALT_ARCHIVE_SOURCE")
            raw = read(path)
            hashes[path] = digest(raw)
            require(hashes[path] == item["sha256"] and len(raw) == item["bytes"], "HALT_ARCHIVE_HASH")
            table = tables[day, name] = {}
            for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
                key = row["ts_code"]
                require(key and key not in table and row["trade_date"] == day, "HALT_ARCHIVE_ROW")
                table[key] = row
            require(name == "limit_list_d" or len(table) >= 2500, "HALT_ARCHIVE_SIZE")
    require(codes and all(_supported(tables, d, t, c) for c in codes), "HALT_ARCHIVE_CONFLICT")
    return hashes


def receipt(t, code):
    return dict(t=t, code=code, **NOTICES[t, code])
