#!/usr/bin/env python3
"""Results service for the kids' practice site (standard library only).

  Open, used by the practice pages:
      GET  /api/kids              -> the names a kid can pick (KIDS, comma-separated)
      POST /api/attempts          -> a test was started or finished
  For parents:
      GET  /kids-results/         -> every attempt and the slowest facts, per kid
      GET  /kids-results/attempt  -> one attempt, question by question (?id=)

The reverse proxy in front must send ONLY /api/* here from the address the kids
use, and publish /kids-results/ somewhere else (another port, or behind a
sign-in), so the kids' side never shows the results. Data: one SQLite file (DB_PATH).
"""
import html, json, os, re, sqlite3, statistics, threading
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KIDS = [k.strip() for k in os.environ.get("KIDS", "").split(",") if k.strip()]
TESTS = {"multiplication-facts": "Multiplication facts"}
DB_PATH = os.environ.get("DB_PATH", "/data/results.db")
MAX_BODY = 64 * 1024
LOCK = threading.Lock()


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS attempts (
            id TEXT PRIMARY KEY, kid TEXT NOT NULL, test TEXT NOT NULL, mode TEXT NOT NULL,
            started_at TEXT, finished_at TEXT, total INTEGER, correct INTEGER, ms INTEGER, facts TEXT)""")


def now():
    return datetime.now(timezone.utc)


def stamp(value):
    """A client time if it is sane (not in the future, not ancient), else now."""
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if t.tzinfo and now() - timedelta(days=400) < t <= now() + timedelta(minutes=5):
            return t.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, TypeError):
        pass
    return now().isoformat(timespec="seconds")


def whole(value, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError("number out of range")
    return value


def record(body):
    """Validate one event and store it. Raises ValueError on anything odd."""
    if not isinstance(body, dict):
        raise ValueError("not an object")
    attempt_id = body.get("id")
    if not isinstance(attempt_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,40}", attempt_id):
        raise ValueError("bad id")
    kid, test, mode, event = body.get("kid"), body.get("test"), body.get("mode"), body.get("event")
    if kid not in KIDS or test not in TESTS or mode not in ("full", "practice") or event not in ("start", "finish"):
        raise ValueError("bad kid, test, mode or event")
    total = whole(body.get("total"), 1, 144)
    with LOCK, db() as con:
        if event == "start":
            con.execute("INSERT OR IGNORE INTO attempts (id, kid, test, mode, started_at, total) VALUES (?,?,?,?,?,?)",
                        (attempt_id, kid, test, mode, stamp(body.get("at")), total))
            return
        correct = whole(body.get("correct"), 0, total)
        ms = whole(body.get("ms"), 0, 4 * 3600 * 1000)
        facts = body.get("facts") or []
        if not isinstance(facts, list) or len(facts) > 144:
            raise ValueError("bad facts")
        clean = [{"a": whole(f.get("a"), 1, 12), "b": whole(f.get("b"), 1, 12),
                  "given": whole(f.get("given"), 0, 999), "ms": whole(f.get("ms"), 0, 3600 * 1000)}
                 for f in facts if isinstance(f, dict)]
        if len(clean) != len(facts):
            raise ValueError("bad facts")
        finished = stamp(body.get("at"))
        con.execute("INSERT OR IGNORE INTO attempts (id, kid, test, mode, total) VALUES (?,?,?,?,?)",
                    (attempt_id, kid, test, mode, total))
        # A finished attempt is never overwritten (a replayed or forged event changes nothing).
        con.execute("""UPDATE attempts SET finished_at=?, total=?, correct=?, ms=?, facts=?
                       WHERE id=? AND kid=? AND finished_at IS NULL""",
                    (finished, total, correct, ms, json.dumps(clean, separators=(",", ":")), attempt_id, kid))


def clock(ms):
    s = ms // 1000
    return f"{s // 60}:{s % 60:02d}"


def when(iso):
    """Rendered in the browser's own time zone by the page script."""
    return f'<time datetime="{html.escape(iso or "")}">{html.escape((iso or "")[:16].replace("T", " "))}</time>' if iso else ""


PAGE_CSS = """
:root{--bg:#f4f7fb;--card:#fff;--ink:#16202e;--muted:#5d6b7e;--line:#d5dde8;--accent:#2563eb;--good:#10b981;--miss:#d97706}
@media (prefers-color-scheme:dark){:root{--bg:#0f1622;--card:#19232f;--ink:#edf2f8;--muted:#9aa8ba;--line:#2c3a4b;--accent:#5b8def;--miss:#f0a23c}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font-family:system-ui,-apple-system,"Segoe UI",sans-serif;padding:1.25rem}
main{max-width:60rem;margin:0 auto}h1{margin:.2rem 0 .2rem}h2{margin:0 0 .6rem}h3{margin:1.2rem 0 .4rem;font-size:1rem;color:var(--muted)}
a{color:var(--accent)}.muted{color:var(--muted)}
section{background:var(--card);border:1px solid var(--line);border-radius:1rem;padding:1.1rem 1.25rem;margin:1rem 0}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(8.5rem,1fr));gap:.6rem}
.stat{background:var(--bg);border-radius:.7rem;padding:.6rem .7rem}.stat b{display:block;font-size:1.35rem;font-variant-numeric:tabular-nums}
.stat span{font-size:.8rem;color:var(--muted)}
.scroll{overflow-x:auto}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums;font-size:.92rem}
th,td{text-align:left;padding:.35rem .6rem .35rem 0;border-bottom:1px solid var(--line);white-space:nowrap}
th{font-size:.78rem;color:var(--muted);font-weight:600}
.pill{display:inline-block;padding:.05rem .5rem;border-radius:1rem;font-size:.78rem;border:1px solid var(--line)}
.pill.no{border-color:var(--miss);color:var(--miss)}
ul.facts{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:.4rem}
ul.facts li{background:var(--bg);border-radius:.6rem;padding:.3rem .6rem;font-variant-numeric:tabular-nums;font-size:.92rem}
ul.facts small{color:var(--muted)}
.grid{display:grid;grid-template-columns:repeat(13,minmax(2.2rem,1fr));gap:2px;font-size:.74rem;text-align:center;font-variant-numeric:tabular-nums;max-width:46rem}
.grid div{padding:.4rem 0;border-radius:3px}.grid .h{font-weight:700;color:var(--muted)}.grid .none{background:var(--bg);color:var(--muted)}
.grid .x{outline:2px solid var(--miss);outline-offset:-2px;font-weight:700}
.key{font-size:.85rem;color:var(--muted);margin:.5rem 0 0}.key i{display:inline-block;width:.9rem;height:.9rem;border-radius:3px;vertical-align:-2px;margin:0 .3rem 0 .8rem}
.key i.x{outline:2px solid var(--miss);outline-offset:-2px}.miss{color:var(--miss);font-weight:700}
"""

PAGE_JS = """
document.querySelectorAll('time[datetime]').forEach(function(t){
  var d=new Date(t.getAttribute('datetime')); if(isNaN(d)) return;
  t.textContent=d.toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
});
"""


def secs(ms):
    return f"{ms / 1000:.1f}"


def time_grid(cells, hi):
    """A 12 x 12 chart. cells: (a, b) -> (seconds text, ms, missed). Slower = darker."""
    out = ['<div class="scroll"><div class="grid"><div class="h">×</div>'] + [f'<div class="h">{b}</div>' for b in range(1, 13)]
    for a in range(1, 13):
        out.append(f'<div class="h">{a}</div>')
        for b in range(1, 13):
            cell = cells.get((a, b))
            if not cell:
                out.append(f'<div class="none" title="{a} × {b}: not asked">·</div>')
                continue
            text, ms, missed = cell
            depth = round(min(1, ms / hi) * 60) if hi else 0
            out.append(f'<div class="{"x" if missed else ""}" title="{a} × {b} = {a * b}: {text} s{", missed" if missed else ""}" '
                       f'style="background:color-mix(in srgb,var(--accent) {depth}%,var(--bg))">{text}</div>')
    out.append('</div></div><p class="key">Seconds per fact.<i style="background:color-mix(in srgb,var(--accent) 8%,var(--bg))"></i>fast'
               '<i style="background:color-mix(in srgb,var(--accent) 60%,var(--bg))"></i>slow<i class="x"></i>missed</p>')
    return "".join(out)


def page(title, body):
    return "".join(['<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
                    f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>',
                    f"<style>{PAGE_CSS}</style></head><body><main>", body, f"<script>{PAGE_JS}</script></main></body></html>"])


def attempt_page(attempt_id):
    """One attempt, question by question. None if there is no such attempt."""
    if not re.fullmatch(r"[A-Za-z0-9-]{8,40}", attempt_id or ""):
        return None
    with db() as con:
        r = con.execute("SELECT * FROM attempts WHERE id=?", (attempt_id,)).fetchone()
    if not r:
        return None
    kind = "full test" if r["mode"] == "full" else "practice round"
    title = f'{r["kid"]}: {TESTS.get(r["test"], r["test"])}, {kind}'
    out = ['<p><a href="/kids-results/">‹ All results</a></p>', f"<h1>{html.escape(title)}</h1>"]
    if not r["finished_at"]:
        out.append(f'<p class="muted">Started {when(r["started_at"])} and not finished, so there is nothing to show.</p>')
        return page(title, "".join(out))
    facts = json.loads(r["facts"] or "[]")
    out.append(f'<p class="muted">Finished {when(r["finished_at"])}</p><section><div class="stats">')
    stats = [(f'{r["correct"]}/{r["total"]}', "correct"), (clock(r["ms"]), "total time"), (secs(r["ms"] / r["total"]) + " s", "average per fact")]
    if facts:
        times = [f["ms"] for f in facts]
        stats += [(secs(statistics.median(times)) + " s", "median per fact"), (secs(max(times)) + " s", "slowest fact")]
    out.append("".join(f'<div class="stat"><b>{html.escape(v)}</b><span>{l}</span></div>' for v, l in stats) + "</div></section>")
    if not facts:
        out.append('<section><p class="muted">This test was taken before per-question times were recorded.</p></section>')
        return page(title, "".join(out))
    cells = {(f["a"], f["b"]): (secs(f["ms"]), f["ms"], f["given"] != f["a"] * f["b"]) for f in facts}
    out.append("<section><h2>Time on each fact</h2>" + time_grid(cells, max(times)) + "</section>")
    out.append('<section><h2>Every question, slowest first</h2><p class="muted">Time counts every visit to the question, '
               'including going back to fix it.</p><div class="scroll"><table><thead><tr><th>Time</th><th>Fact</th>'
               "<th>Answer</th><th>Typed</th><th>Result</th><th>Asked</th></tr></thead><tbody>")
    for n, f in sorted(enumerate(facts, 1), key=lambda nf: -nf[1]["ms"]):
        right = f["given"] == f["a"] * f["b"]
        out.append(f'<tr><td><b>{secs(f["ms"])} s</b></td><td>{f["a"]} × {f["b"]}</td><td>{f["a"] * f["b"]}</td><td>{f["given"]}</td>'
                   f'<td>{"✓ Correct" if right else "<span class=miss>✕ Missed</span>"}</td><td>#{n}</td></tr>')
    out.append("</tbody></table></div></section>")
    return page(title, "".join(out))


def results_page():
    with db() as con:
        rows = con.execute("SELECT * FROM attempts ORDER BY COALESCE(finished_at, started_at) DESC").fetchall()
    out = [
           "<h1>Kids' results</h1>",
           '<p class="muted">Every attempt at the practice tests. '
           'A kid picks their own name on the test, so a name is only as reliable as that tap.</p>']
    for kid in KIDS:
        mine = [r for r in rows if r["kid"] == kid]
        full = [r for r in mine if r["mode"] == "full"]
        done = [r for r in full if r["finished_at"]]
        unfinished = len(full) - len(done)
        practice = sum(1 for r in mine if r["mode"] == "practice" and r["finished_at"])
        best = min(done, key=lambda r: (-r["correct"], r["ms"]), default=None)
        last = done[0] if done else None
        out.append(f"<section><h2>{html.escape(kid)}</h2>")
        if not mine:
            out.append('<p class="muted">No attempts yet.</p></section>')
            continue
        stats = [(str(len(full)), "full tests started"), (str(len(done)), "finished"), (str(unfinished), "not finished"),
                 (str(practice), "practice rounds"),
                 (f'{best["correct"]}/{best["total"]} in {clock(best["ms"])}' if best else "–", "best"),
                 (f'{last["correct"]}/{last["total"]} in {clock(last["ms"])}' if last else "–", "latest")]
        out.append('<div class="stats">' + "".join(f'<div class="stat"><b>{html.escape(v)}</b><span>{l}</span></div>' for v, l in stats) + "</div>")

        # Facts missed most, over the finished full tests that carry answers.
        missed, asked = {}, 0
        for r in done:
            facts = json.loads(r["facts"] or "[]")
            asked += 1 if facts else 0
            for f in facts:
                if f["given"] != f["a"] * f["b"]:
                    missed[(f["a"], f["b"])] = missed.get((f["a"], f["b"]), 0) + 1
        if missed:
            top = sorted(missed.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
            out.append(f"<h3>Facts missed most (over {asked} finished test{'s' if asked != 1 else ''})</h3><ul class=\"facts\">")
            out += [f"<li><b>{a} × {b}</b> = {a * b} · missed {n}×</li>" for (a, b), n in top]
            out.append("</ul>")

        # How long each fact usually takes: the median over every finished attempt that timed it.
        times, misses = {}, {}
        for r in mine:
            for f in json.loads(r["facts"] or "[]") if r["finished_at"] else []:
                times.setdefault((f["a"], f["b"]), []).append(f["ms"])
                if f["given"] != f["a"] * f["b"]:
                    misses[(f["a"], f["b"])] = misses.get((f["a"], f["b"]), 0) + 1
        if times:
            usual = {k: statistics.median(v) for k, v in times.items()}
            slowest = sorted(usual.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
            out.append("<h3>Slowest facts (usual time, over every test and practice round)</h3><ul class=\"facts\">")
            for (a, b), ms in slowest:
                n, m = len(times[(a, b)]), misses.get((a, b), 0)
                out.append(f"<li><b>{a} × {b}</b> · {secs(ms)} s <small>asked {n}×{f', missed {m}×' if m else ''}</small></li>")
            out.append("</ul><h3>Usual time on every fact</h3>")
            out.append(time_grid({k: (secs(ms), ms, k in misses) for k, ms in usual.items()}, max(usual.values())))

        out.append('<h3>Attempts (open one to see each question)</h3><div class="scroll"><table><thead><tr><th>When</th><th>Test</th><th>Kind</th>'
                   "<th>Score</th><th>Percent</th><th>Time</th><th>Per fact</th><th>Missed</th></tr></thead><tbody>")
        for r in mine[:200]:
            kind = "Full test" if r["mode"] == "full" else "Practice"
            if not r["finished_at"]:
                out.append(f'<tr><td>{when(r["started_at"])}</td><td>{html.escape(TESTS.get(r["test"], r["test"]))}</td><td>{kind}</td>'
                           '<td colspan="5"><span class="pill no">started, not finished</span></td></tr>')
                continue
            facts = json.loads(r["facts"] or "[]")
            wrong = [f for f in facts if f["given"] != f["a"] * f["b"]]
            wrong_text = ", ".join(f'{f["a"]}×{f["b"]}' for f in wrong[:10]) + (f" +{len(wrong) - 10} more" if len(wrong) > 10 else "")
            if not facts and r["correct"] < r["total"]:
                wrong_text = "(not recorded)"
            link = f'<a href="/kids-results/attempt?id={r["id"]}" title="Each question">{when(r["finished_at"])} ›</a>'
            out.append(f'<tr><td>{link if facts else when(r["finished_at"])}</td><td>{html.escape(TESTS.get(r["test"], r["test"]))}</td><td>{kind}</td>'
                       f'<td>{r["correct"]}/{r["total"]}</td><td>{r["correct"] * 100 // r["total"]}%</td><td>{clock(r["ms"])}</td>'
                       f'<td>{r["ms"] / r["total"] / 1000:.1f} s</td><td>{html.escape(wrong_text)}</td></tr>')
        out.append("</tbody></table></div></section>")
    return page("Kids' results", "".join(out))


class Handler(BaseHTTPRequestHandler):
    server_version = "kids-api"

    def reply(self, code, body, kind="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        path = url.path
        if path == "/api/kids":
            self.reply(200, {"kids": KIDS})
        elif path == "/kids-results":
            self.send_response(301); self.send_header("Location", "/kids-results/"); self.end_headers()
        elif path == "/kids-results/":
            self.reply(200, results_page(), "text/html")
        elif path == "/kids-results/attempt":
            body = attempt_page((parse_qs(url.query).get("id") or [""])[0])
            self.reply(200, body, "text/html") if body else self.reply(404, "No such attempt.", "text/plain")
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/api/attempts":
            return self.reply(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                return self.reply(413, {"error": "too large"})
            record(json.loads(self.rfile.read(length)))
        except (ValueError, AttributeError, TypeError):
            return self.reply(400, {"error": "bad request"})
        self.reply(200, {"ok": True})

    def log_message(self, fmt, *args):
        if self.command == "POST":
            super().log_message(fmt, *args)


if __name__ == "__main__":
    init()
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler).serve_forever()
