"""Reviewed full-session T suspensions, used after the full-pool signal is sealed."""
from functools import wraps

# Issuer 2026-109, p. 1, suspension table. Key by auction date, never by exit date.
# Pin the reviewed PDF in the outcome evidence; no live lookup or price inference.
FULL_DAY = {
    ("20261222", "603360.SH"): (
        "百傲化学",
        "https://static.cninfo.com.cn/finalpage/2026-12-22/1225737099.PDF",
        "ea78de403df06e1171e3cfb2f32bfc5c368a632871f1a4c17f46da8316eacce5",
    ),
}


def with_entry_evidence(settle):
    @wraps(settle)
    def checked(d, code, asof, market):
        result = settle(d, code, asof, market)
        t = result["t"]
        notice = FULL_DAY.get((t, code))
        if not notice or result["state"] != "UNKNOWN" or result["reason"] != "MISSING_T_DAILY_OR_LIMIT":
            return result
        name, url, digest = notice
        if (t > str(asof) or result["code"] != code or result["observed_through"] != t
                or any(result.get(k) is not None for k in (
                    "known_date", "exit_date", "entry_price", "exit_price", "shares",
                    "fee_fen", "notional_fen", "net_fen", "net_return"))):
            return result
        # Archive.table validates the six-file receipt before exposing the dated rows.
        for table in ("daily", "stk_auction", "daily_basic"):
            quotes = market.table(t, table)
            if not quotes or code in quotes:
                return result
        if (market.table(t, "stock_basic").get(code, {}).get("name") != name
                or market.table(t, "stk_limit").get(code, {}).get("trade_date") != t):
            return result
        market.sources[url] = digest
        return dict(result, state="NO_FILL", reason="NO_FILL_SUSPENDED", known_date=t)
    return checked
