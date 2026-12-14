"""Recover disrupted Pages reads using copies of the admitted site files only."""
from base64 import b64encode
import json
import re

from .policy import digest

PREFIX = "outputs/decision/"
PROFIT = PREFIX + "candidate_profit_v1/"
LAB = PREFIX + "profit_research/"


def ranking_bytes(site, revision, rejected, read):
    """Pin the current files, never a nearest day or an unfiltered source index."""
    files = {}
    d = revision["signal_date"]
    if not re.fullmatch(r"[0-9]{8}", d):
        return files

    def add(path, raw, expected):
        if not raw or len(raw) > 2_000_000 or digest(raw) != expected:
            raise ValueError("Invalid recovery file " + path)
        files[path] = [expected, b64encode(raw).decode("ascii")]

    try:
        path = PREFIX + "three_rank_index.json"
        raw = read(site, path)
        ix = json.loads(raw)
        if (ix["latest_signal_date"] == d and ix["latest_bundle_sha256"] == revision["primary_d_bundle_sha256"]
                and ix["latest_exec_date"] == revision["primary_d_exec_date"]
                and ix["latest_exit_date"] == revision["primary_d_exit_date"]):
            add(path, raw, digest(raw))
            for role, ext in (("contract", ".json"), ("csv", ".csv")):
                path = PREFIX + "three_rank_top10_" + d + ext
                if ix["latest_" + role + "_url"] == path:
                    add(path, read(site, path), ix["latest_" + role + "_sha256"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("::warning::No full P0 recovery copy:", exc)

    path = PROFIT + "index.json"
    delivery = revision.get("candidate_profit_delivery", {})
    if revision.get("candidate_profit_index_url") != path or delivery.get("status") == "UNAVAILABLE":
        return files
    try:
        raw = read(site, path)
        add(path, raw, revision["candidate_profit_index_sha256"])
        if d in rejected or any(item["signal_date"] == d for item in delivery.get("excluded_days", [])):
            return files
        matches = [e for e in json.loads(raw)["days"] if e["signal_date"] == d]
        path = PROFIT + "day_" + d + ".json"
        if len(matches) == 1 and matches[0]["path"] == path:
            entry = matches[0]
            raw = read(site, path)
            day = json.loads(raw)
            if all(day[k] == entry[k] for k in ("signal_date", "p0_file_sha256", "snapshot_file_sha256")):
                add(path, raw, entry["sha256"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("::warning::No full profit recovery copy:", exc)
    return files


def mirrors(site, read, write, revision_bytes, html, rc25):
    # This immutable core revision is taken before optional account/market
    # bindings. It is used only when the normal revision cannot be read.
    write(site, "revision-backup.json", revision_bytes)
    write(site, "recovery/rc25.json", rc25)
    write(site, "daily.html", html)
    try:
        write(site, LAB + "lab.html", read(site, LAB + "index.html"))
        pointer = read(site, LAB + "latest.json")
        info = json.loads(pointer)
        sha = info["sha256"]
        if not re.fullmatch("[a-f0-9]{64}", sha):
            raise ValueError("Bad research SHA")
        path = "versions/" + sha + ".json"
        if info["path"] != path:
            raise ValueError("Bad research pointer")
        dataset = read(site, LAB + path)
        if digest(dataset) != sha:
            raise ValueError("Bad research data")
        write(site, LAB + "recovery/" + path, dataset)
        write(site, LAB + "recovery/latest.json", pointer)
    except (KeyError, ValueError, OSError, TypeError) as exc:
        # Never block publication of the formal ranking for optional research.
        print("::warning::Research mirror unavailable:", exc)


def harden(text, replace, revision, files):
    # Only literal site paths, hashes and Base64 are interpolated into JS.
    release = [revision.get(k) for k in ("head_sha", "run_id", "signal_date", "primary_d_bundle_sha256")]
    payload = json.dumps([release, files], separators=(",", ":")).replace("<", "\\u003c")
    anchor = '    async function readPageResourceBytes(url) {'
    js = """
    const [recoveryRelease, recoveryFiles] = __RECOVERY__;
    function matchesRecovery(rev) {
      return !!rev && /^[0-9a-f]{40}$/.test(rev.head_sha) && !!rev.run_id &&
        [rev.head_sha,rev.run_id,rev.signal_date,rev.primary_d_bundle_sha256].every((v,i)=>v===recoveryRelease[i]);
    }
    async function recoverRanking(path, expected, failure) {
      const copy = recoveryFiles[path];
      if (location.protocol === "file:" || !Object.hasOwn(recoveryFiles,path) ||
          (expected !== null && copy[0] !== expected) ||
          !matchesRecovery(await publishedRevisionMetadata())) throw failure;
      const bytes = Uint8Array.from(atob(copy[1]), c=>c.charCodeAt(0));
      if (await sha256Hex(bytes) !== copy[0]) throw failure;
      console.warn("已核验同次发布的备用文件", path);
      return bytes;
    }
""".replace("__RECOVERY__", payload)
    text = replace(text, anchor, js + anchor)
    text = replace(text, "盈利模型研究台 ↗</a>", '盈利模型研究台 ↗</a>'
                   '<a href="outputs/decision/profit_research/lab.html" target="_blank" '
                   'rel="noopener noreferrer">研究台备用入口 ↗</a>')
    # Do not memoize HTTP 200 empty bodies for the lifetime of the tab.
    text = replace(text, "          return new Uint8Array(await response.arrayBuffer());", """
          const bytes = new Uint8Array(await response.arrayBuffer());
          if (!bytes.length) throw new Error("页面返回空文件");
          return bytes;""")
    text = replace(text, "      const revision = JSON.parse(new TextDecoder().decode(await readPageResourceBytes(revisionUrl)));", """
      let revision;
      try {
        revision = JSON.parse(new TextDecoder().decode(await readPageResourceBytes(revisionUrl)));
      } catch (error) {
        const alt = new URL("revision-backup.json", location.href);
        revision = strictJsonFromBytes(await readPageResourceBytes(alt.href), "备用发布版本");
        if (!matchesRecovery(revision)) throw error;
      }""")
    text = replace(text, "        // A Pages fallback must stay on the exact deployed revision.", """
        if (path.startsWith("outputs/decision/three_rank_") && Object.hasOwn(recoveryFiles,path)) {
          try {
            const bytes = await recoverRanking(path, null, pagesError);
            return kind === "bytes" ? bytes : strictJsonFromBytes(bytes, "备用晋级榜");
          } catch (_) { /* retain the exact revision fallback below */ }
        }
        // A Pages fallback must stay on the exact deployed revision.""")
    # Keep the original SHA, strict JSON parser and all model/day checks below.
    text = replace(text, '\n      const bytes = await fetchPagesOnlyPath(path, "bytes");', """
      let bytes;
      try {
        bytes = await fetchPagesOnlyPath(path, "bytes");
        if (Object.hasOwn(recoveryFiles,path) && await sha256Hex(bytes) !== expectedSha256)
          throw new Error(label + "字节SHA256不一致");
      } catch (error) {
        bytes = await recoverRanking(path, expectedSha256, error);
      }""")
    return text
