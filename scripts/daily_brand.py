"""Apply edition identity to the verified daily page before recording its delivery digest."""
from urllib.parse import quote


EDITIONS = {"formal": ("正式版", "#78e4bb"), "full": ("全池版", "#ffd080")}

STYLE = """<style>
    .brand .dc20-name { display:flex; align-items:center; gap:8px; white-space:nowrap; }
    .dc20-name img { flex:none; }
    .dc20-edition { color:var(--edition); font-size:14px; font-weight:700; }
    .dc20-section { border-left:1px solid #52635e; padding-left:10px; margin-left:2px;
                    color:#cbd9d4; font-weight:500; font-size:14px; line-height:1.1; }
    @media (max-width:365px) { .dc20-section { display:none; } }
</style>"""


def daily_brand(raw: bytes, side: str) -> bytes:
    """Leave non-dashboard content and previously branded pages unchanged."""
    if '<h1>DC20 · 每日名单'.encode() not in raw:
        return raw
    edition, accent = EDITIONS[side]
    title = f"DC20 {edition} · 每日名单"
    # The D silhouette and three steps share a single drawing at tab and header sizes.
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
           f'<path fill="{accent}" d="M2 6Q2 2 6 2H16a14 14 0 1 1 0 28H6q-4 0-4-4Z"/>'
           '<path fill="#142722" d="M8 17h4v6H8zm6-4h4v10h-4zm6-4h4v14h-4z"/></svg>')
    icon = "data:image/svg+xml," + quote(svg)
    head = f'<link rel="icon" type="image/svg+xml" href="{icon}">\n  ' + STYLE
    html = raw.decode("utf-8")
    if side == "formal":
        # The deploy workflow checks the frozen source title in the served bytes.
        # Set the browser title immediately, before any view-specific scripts run.
        head = f'<script id="dc20-daily-title">document.title = "{title}";</script>\n  ' + head
    else:
        # Full-pool entries are self-contained, including the rescue template.
        html = html.replace("default-src 'none';", "default-src 'none'; img-src data:;", 1)
        html = html.replace("<title>DC20 · 每日名单</title>", f"<title>{title}</title>", 1)
        html = html.replace("$('branch').textContent=data.label;", "", 1)
        # Preserve the independent subpage titles when leaving the list.
        for route in ("'DC20 · '+{}+' · 全池版'", "'DC20 · '+data.label+' · '+{}"):
            original = route.format("(title||'每日名单')")
            html = html.replace(f"document.title={original};",
                                f"document.title=title ? {route.format('title')} : '{title}';", 1)
    heading = (f'<h1 class="dc20-name" style="--edition:{accent}" aria-label="{title}">'
               f'<img width="24" height="24" alt="" src="{icon}">'
               f'DC20 <span class="dc20-edition">{edition}</span>'
               '<span class="dc20-section">每日名单</span></h1>')
    start = html.index("<h1>DC20 · 每日名单")
    end = html.index("</h1>", start) + len("</h1>")
    html = html[:start] + heading + html[end:]
    return html.replace("</title>", "</title>\n  " + head, 1).encode("utf-8")
