# SSE 2027 calendar extension

Official source: https://www.sse.com.cn/disclosure/announcement/general/c/c_20261223_10841920.shtml
Official annual calendar: https://www.sse.com.cn/disclosure/dealinstruc/closed/
Notice: 上证函〔2026〕4229号, published 2026-12-23; browser-verified 2026-12-24.

The CSV covers every date from 2027-01-01 through 2027-12-31. Weekends and the seven official holiday periods are closed, including weekend make-up workdays. It has 243 open sessions. The first previous session is the already verified 2026-12-31.

SHA-256: `65eb9971c16489348b19bf14a0d071b2f068e4f2a8abcd9776a201bb84b424fa`

Only full_pool_daily.yml uses this fallback. Existing reviewed repository-variable overrides still take precedence. calendar_extension.combine preserves all legacy rows and validates continuity and previous-session links. No existing frozen signal, source receipt, rank, trade rule or settled amount is rewritten. The calendar still fails closed at its finite end.
