    // Display evidence only. Full-day notices are keyed by exact T and exchange code.
    // No entry here can supply a price, amend a frozen roster or settle a position.
    const fullDayNotices = new Map([
      ["20261222/603360.SH", "https://static.cninfo.com.cn/finalpage/2026-12-22/1225737099.PDF#page=1"]
    ]);

    function resolveDailyQuotes(codes, execDate, dailyRows, limitRows) {
      // The caller already verified both files and their trading dates. Keep a
      // duplicate distinct from an absent bar, never use the last copy as truth.
      function index(source) {
        const byCode = new Map();
        for (const row of source) {
          if (!row.ts_code) throw new Error("T行情无法识别证券代码");
          byCode.set(row.ts_code, byCode.has(row.ts_code) ? null : row);
        }
        return byCode;
      }
      const daily = index(dailyRows), limits = index(limitRows);
      const price = value => /^\d+(?:\.\d+)?$/.test(value) && Number(value) > 0 ? finiteNumber(value) : null;
      return codes.map(code => {
        const bar = daily.get(code), bound = limits.get(code);
        const notice = fullDayNotices.get(execDate + "/" + code);
        const unknown = {ts_code:code, t_close:null, t_close_change:null, t_up_limit:null,
          continuation_limit_up_hit:null, validation_status:"MISSING_T_TRUTH"};
        if (notice && bar === undefined) {
          return {...unknown, suspension_notice:notice, quote_issue:"T 日全天停牌，查看公司公告"};
        }
        if (notice) return {...unknown, quote_issue:"停牌公告与行情冲突"};
        if (bar === null) return {...unknown, quote_issue:"T 日收盘行情重复"};
        const close = price(bar?.close), prior = price(bar?.pre_close);
        const upper = price(bound?.up_limit);
        if (close === null) return {...unknown, quote_issue:bar ? "T 日收盘价异常" : "T 日缺少收盘行情"};
        if (upper !== null && close > upper + 1e-6) {
          return {...unknown, quote_issue:"收盘价超过涨停价，行情待核验"};
        }
        // A missing prior close only prevents the return calculation. A missing
        // upper bound only prevents the promotion decision.
        const quoted = {...unknown, t_close:close,
          t_close_change:prior === null ? null : finiteNumber(close / prior - 1)};
        if (upper === null) return {...quoted, quote_issue:bound === null ? "T 日涨停价重复" : "T 日涨停价缺失或异常"};
        return {...quoted, t_up_limit:upper, quote_issue:prior === null ? "前收盘价缺失或异常" : null,
          continuation_limit_up_hit:Math.abs(close - upper) <= Math.max(1e-6, upper * 1e-8) ? 1 : 0,
          validation_status:"T_VERIFIED_PENDING_T1", validation_status_label:"T已验证 · 等待T+1"};
      });
    }

    function checkDailyQuoteAgreement(quotes, observation) {
      if (!["READY","PARTIAL"].includes(quotes?.status) || observation?.status !== "READY") return;
      const byCode = new Map(observation.rows.map(row => [row.ts_code, row]));
      const conflicts = new Set();
      for (const q of quotes.rows) {
        const hit = byCode.get(q.ts_code)?.continuation_limit_up_hit;
        if (hit != null && (q.suspension_notice ||
            (q.continuation_limit_up_hit != null && hit !== q.continuation_limit_up_hit))) {
          conflicts.add(q.ts_code);
        }
      }
      if (!conflicts.size) return;
      // Reject both sides of a disagreement before the first render.
      const all = conflicts.size === quotes.rows.length;
      quotes.status = all ? "INVALID_T_TRUTH" : "PARTIAL";
      observation.status = all ? "OBSERVATION_INVALID" : "PARTIAL";
      quotes.rows = quotes.rows.map(q => conflicts.has(q.ts_code) ? {
        ts_code:q.ts_code, continuation_limit_up_hit:null, t_close_change:null,
        validation_status:"INVALID_T_TRUTH", quote_issue:"T 收盘行情与逐股观察冲突"
      } : q);
      observation.rows = observation.rows.map(r => conflicts.has(r.ts_code) ? {
        ts_code:r.ts_code, continuation_limit_up_hit:null, actual_net_return:null,
        validation_status:"OBSERVATION_INVALID"
      } : r);
    }

    function dailyQuoteCells(row, contract) {
      const label = row.continuation_status_label || continuationLabel(row.continuation_limit_up_hit);
      const text = label === threeRankTruthStatusLabel("MISSING_T_TRUTH", contract) ? "待更新" : label;
      const known = fullDayNotices.get(contract.exec_date + "/" + row.ts_code);
      const notice = known && row.t_suspension_notice === known ? known : null;
      const promotion = notice
        ? `<a href="${escapeHtml(notice)}" target="_blank" rel="noopener noreferrer" aria-label="${escapeHtml(row.name)} T 日全天停牌，查看公告">停牌</a>`
        : escapeHtml(text);
      const change = finiteNumber(row.t_close_change);
      const close = change != null ? signedPct(change) : notice ? "—" : row.t_quote_issue ? "待核验" : "待更新";
      const hint = row.t_quote_issue || "T日收盘涨跌幅按前收盘价计算，与买入后收益分开";
      return `<td class="${row.continuation_limit_up_hit === 1 ? "positive" : ""}" data-field="t-promotion" title="${escapeHtml(row.t_quote_issue || label)}">${promotion}</td>
          <td class="${valueTone(change)}" data-field="t-close-change" title="${escapeHtml(hint)}">${close}</td>`;
    }
