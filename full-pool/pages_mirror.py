"""Optionally refresh the public Pages backup from one immutable full-pool commit."""
import base64
import gzip
import io
import json
import re
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import HTTPRedirectHandler, Request, build_opener

from channel import REF, REPO, check, digest, dump, sha, validate

TARGET = Path("_site/full-pool")
META_LIMIT = 16_384
PACKET_LIMIT = 8_000_000
BODY_LIMIT = 32_000_000


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read(url, limit):
    req = Request(url, headers={"User-Agent": "DC20-full-pool-pages"})
    with build_opener(NoRedirect).open(req, timeout=3) as response:
        raw = response.read(limit + 1)
        check(response.status == 200 and 0 < len(raw) <= limit, "invalid response")
        return raw


def verify(audit, raw, previous):
    fingerprint = digest(raw)
    check(audit["files"]["latest.json"] == fingerprint, "packet digest")
    meta = {k: audit[k] for k in ("asof", "d", "days", "rows")}
    check(all(v >= previous[k] for k, v in meta.items()), "mirror regression")
    packet = json.loads(raw.decode())
    check(set(packet) == {"version", "asof", "sha256", "payload"} and
          type(packet["version"]) is int and packet["version"] == 1 and
          packet["asof"] == meta["asof"], "packet identity")
    compressed = base64.b64decode(packet["payload"], validate=True)
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:
        body = stream.read(BODY_LIMIT + 1)
    check(len(body) <= BODY_LIMIT and digest(body) == packet["sha256"], "body digest")
    data = json.loads(body.decode())
    check(type(meta["days"]) is int and type(meta["rows"]) is int and
          data["label"] == "全池研究" and data["asof"] == meta["asof"] and
          len(data["days"]) == meta["days"] and len(data["rows"]) == meta["rows"] and
          validate(data) == meta["d"], "full-pool identity")
    dates = {data["asof"]}
    for day in data["days"]:
        dates.update((day["d"], day["t"], day["scheduled_exit"]))
    for value in dates:
        check(re.fullmatch("[0-9]{8}", value) and date.fromisoformat(value), "bad date")
    for row in data["rows"]:
        check(all(row[k] in dates for k in ("d", "t", "scheduled_exit")) and
              (row["state"] == "SETTLED" or (row["net_return"] is None and row["net_fen"] is None)),
              "invalid public row")
    check(not re.search(rb"<[a-z!/?]", dump(data), re.I), "unsafe markup")
    return dict(meta, files={"latest.json": fingerprint})


def refresh():
    manifest = TARGET / "mirror.json"
    check(not TARGET.parent.is_symlink() and not TARGET.is_symlink() and
          not manifest.is_symlink() and manifest.is_file() and
          manifest.stat().st_size <= META_LIMIT, "missing or unsafe Pages mount")
    previous = json.loads(manifest.read_bytes())
    ref = json.loads(read(f"https://api.github.com/repos/{REPO}/git/ref/heads/{REF}", META_LIMIT))
    check(ref["ref"] == "refs/heads/" + REF and ref["object"]["type"] == "commit", "wrong ref")
    commit = sha(ref["object"]["sha"])
    base = f"https://raw.githubusercontent.com/{REPO}/{commit}/"
    audit = json.loads(read(base + "audit.json", META_LIMIT))
    raw = read(base + "latest.json", PACKET_LIMIT)
    meta = verify(audit, raw, previous)
    for key in ("version", "build"):
        if key in previous:
            meta[key] = previous[key]
    packet = TARGET / ("snapshot-" + meta["files"]["latest.json"] + ".json")
    check(not packet.is_symlink(), "unsafe snapshot path")
    # Publish the immutable bytes first. Any interrupted update keeps the previous pointer usable.
    with TemporaryDirectory(dir=TARGET) as tmp:
        ready = Path(tmp) / "ready"
        ready.write_bytes(raw)
        ready.replace(packet)
        ready.write_bytes(dump(meta))
        ready.replace(manifest)
    print("Full-pool Pages mirror", meta["d"], commit)


if __name__ == "__main__":
    try:
        check(sys.argv[1:] == [str(TARGET)], "invalid target")
        refresh()
    except Exception as exc:
        print("::warning::Full-pool Pages backup unchanged:", type(exc).__name__)
