#!/usr/bin/env python3
"""
Early Radar Agent — a personal free-mint NFT scout for Fly.io Hack-mas 2026.

Runs on a Fly.io Sprite. It reads Ali's public Early Radar feed, scores the
free-mint candidates, and serves a gloriously tacky ugly-sweater web UI.

Sprites connectors: all third-party API calls (GitHub, OpenRouter) go through
the Sprites connector gateway, so no API keys ever live on the Sprite:

    Sprites 2: http://sprite.internal/v1/gateway/<provider>/<connection_id>/<path>
    Sprites 1: https://api.sprites.dev/v1/gateway/<provider>/<connection_id>/<path>

No Authorization header is sent — the gateway injects credentials server-side.
If no connector is connected yet, the agent degrades gracefully: it says so in
the UI/API and writes the daily report to a local file instead.

Pure Python stdlib. No dependencies, no secrets in this repo.
"""

import html
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

# --------------------------------------------------------------------------- #
# Config (env only — never hard-code keys; there are none to hard-code)
# --------------------------------------------------------------------------- #
PORT = int(os.environ.get("PORT", "8080"))
FEED_URL = os.environ.get(
    "FEED_URL", "https://early-radar.go.altare.global/api/candidates")
FEED_FALLBACK_URL = os.environ.get(
    "FEED_FALLBACK_URL", "https://early-radar.go.altare.global/api/projects.json")
GITHUB_REPO = os.environ.get("GITHUB_REPO", "").strip()          # "owner/name"
GATEWAY_OVERRIDE = os.environ.get("CONNECTOR_GATEWAY_URL", "").strip().rstrip("/")
OPENROUTER_MODEL = os.environ.get("OPENROUTER_MODEL", "openrouter/free")
REPORT_PATH = os.environ.get(
    "REPORT_PATH",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "daily-report.md"))
TOP_N = int(os.environ.get("TOP_N", "10"))

# Gateway bases, Sprites 2 first, then Sprites 1.
GATEWAY_BASES = ([GATEWAY_OVERRIDE] if GATEWAY_OVERRIDE else []) + [
    "http://sprite.internal/v1/gateway",
    "https://api.sprites.dev/v1/gateway",
]
# Candidate list endpoints tried during connector discovery.
LIST_SUFFIXES = ["/list", "/connectors", "/connections", ""]

USER_AGENT = "early-radar-agent/1.0 (hackmas)"

# --------------------------------------------------------------------------- #
# Tiny HTTP helper
# --------------------------------------------------------------------------- #

def http_json(url, method="GET", payload=None, timeout=10):
    """Return (status, parsed_json_or_None). Never raises."""
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Accept", "application/json")
    if data:
        req.add_header("Content-Type", "application/json")
    # NOTE: deliberately no Authorization header — the Sprites gateway adds
    # credentials itself; the key stays off this machine.
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            try:
                return resp.status, json.loads(body) if body else None
            except json.JSONDecodeError:
                return resp.status, None
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            return e.code, None
    except Exception:
        return None, None


# --------------------------------------------------------------------------- #
# Connector discovery (Sprites gateway)
# --------------------------------------------------------------------------- #
_connector_cache = {"at": 0.0, "value": None}
CONNECTOR_CACHE_TTL = 60  # seconds; also caches the "not connected" result


def _extract_connections(payload):
    """Normalise whatever shape the gateway list endpoint returns."""
    items = []
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        for key in ("connectors", "connections", "items", "data"):
            if isinstance(payload.get(key), list):
                items = payload[key]
                break
        else:
            # Maybe {provider: connection_id, ...}
            items = [{"provider": k, "id": v} for k, v in payload.items()
                     if isinstance(v, (str, int))]
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        provider = str(it.get("provider") or it.get("type")
                       or it.get("name") or it.get("service") or "").lower()
        conn_id = it.get("connection_id") or it.get("id") or it.get("connectionId")
        if provider and conn_id:
            out.append({"provider": provider, "id": str(conn_id)})
    return out


def discover_connectors(force=False):
    """
    Find connected Sprites connectors.

    Returns {"gateway": base_or_None, "connections": [{provider, id}, ...],
             "state": "connected" | "not_connected"}.
    """
    now = time.time()
    if not force and _connector_cache["value"] is not None \
            and now - _connector_cache["at"] < CONNECTOR_CACHE_TTL:
        return _connector_cache["value"]

    result = {"gateway": None, "connections": [], "state": "not_connected"}
    for base in GATEWAY_BASES:
        for suffix in LIST_SUFFIXES:
            status, payload = http_json(base + suffix, timeout=3)
            if status == 200 and payload is not None:
                conns = _extract_connections(payload)
                result = {"gateway": base, "connections": conns,
                          "state": "connected" if conns else "not_connected"}
                _connector_cache.update(at=now, value=result)
                return result
    _connector_cache.update(at=now, value=result)
    return result


def connector_url(discovery, provider_substr, path):
    """Build a gateway URL for a provider, or None if not connected."""
    if not discovery.get("gateway"):
        return None
    for conn in discovery["connections"]:
        if provider_substr in conn["provider"]:
            return (f"{discovery['gateway']}/{conn['provider']}/"
                    f"{conn['id']}/{path.lstrip('/')}")
    return None


# --------------------------------------------------------------------------- #
# Feed fetch + normalisation
# --------------------------------------------------------------------------- #
SAMPLE_CANDIDATES = [
    {"name": "SAMPLE — Trollface King Genesis", "chain": "ink",
     "contract": "0x0000000000000000000000000000000000000001",
     "mint_price_wei": 0, "total_supply": 42, "max_supply": 1000,
     "deployer_projects": 1, "deployer_age": "1 years ago",
     "twitter": "https://x.com/example", "source": "both",
     "max_per_wallet": 2, "sample": True},
    {"name": "SAMPLE — Ugly Sweater Reindeer Club", "chain": "robinhood",
     "contract": "0x0000000000000000000000000000000000000002",
     "mint_price_wei": 0, "total_supply": 800, "max_supply": 1000,
     "deployer_projects": 2, "deployer_age": "3 months ago",
     "twitter": "https://x.com/example", "source": "mintgo",
     "max_per_wallet": 1, "sample": True},
    {"name": "SAMPLE — Serial Launcher Slop #79", "chain": "bnb",
     "contract": "0x0000000000000000000000000000000000000003",
     "mint_price_wei": 0, "total_supply": 5, "max_supply": None,
     "deployer_projects": 79, "deployer_age": "2 weeks ago",
     "twitter": None, "source": "mintgo",
     "max_per_wallet": None, "sample": True},
    {"name": "SAMPLE — Mystery Mint (no data)", "chain": "ethereum",
     "contract": "0x0000000000000000000000000000000000000004",
     "mint_price_wei": 0, "total_supply": None, "max_supply": None,
     "deployer_projects": None, "deployer_age": "",
     "twitter": None, "source": "mintgo",
     "max_per_wallet": None, "sample": True},
]


def _normalise(raw):
    """Accept both feed shapes (/api/candidates and /api/projects.json)."""
    return {
        "name": raw.get("name") or raw.get("slug") or "Unnamed mint",
        "chain": (raw.get("chain") or "unknown").lower(),
        "contract": raw.get("contract") or "",
        "mint_price_wei": raw.get("mint_price_wei", raw.get("price_wei", 0)),
        "total_supply": raw.get("total_supply", raw.get("supply_minted")),
        "max_supply": raw.get("max_supply", raw.get("supply_max")),
        "deployer": raw.get("deployer") or "",
        "deployer_projects": raw.get("deployer_projects"),
        "deployer_age": raw.get("deployer_age") or "",
        "twitter": raw.get("twitter") or raw.get("x_handle"),
        "source": raw.get("source") or "",
        "seadrop": bool(raw.get("seadrop")),
        "max_per_wallet": raw.get("max_per_wallet"),
        "serial_launcher": bool(raw.get("serial_launcher")),
        "seen_at": raw.get("seen_at") or raw.get("start_time")
                   or raw.get("start_ts"),
        "sample": bool(raw.get("sample")),
    }


def fetch_candidates():
    """Return (candidates, feed_state). Falls back to labeled sample data."""
    for url, key in ((FEED_URL, "candidates"), (FEED_FALLBACK_URL, "projects")):
        status, payload = http_json(url, timeout=12)
        if status == 200 and isinstance(payload, dict) \
                and isinstance(payload.get(key), list) and payload[key]:
            return [_normalise(c) for c in payload[key]], f"live:{url}"
    return [_normalise(c) for c in SAMPLE_CANDIDATES], "sample (feed unreachable)"


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #

def score_candidate(c, now=None):
    """Score 0-100 with human-readable reasons. Deterministic, no LLM needed."""
    now = now or time.time()
    score, reasons = 0, []

    if not c["mint_price_wei"]:
        score += 25
        reasons.append("free mint (+25)")
    else:
        reasons.append("not free — penalised by omission")

    if c["max_supply"]:
        score += 8
        reasons.append(f"max supply known: {c['max_supply']:,} (+8)")
    if c["total_supply"] is not None:
        score += 4
        reasons.append(f"minted so far: {c['total_supply']:,} (+4)")

    if c["max_supply"] and c["total_supply"] is not None and c["max_supply"] > 0:
        ratio = c["total_supply"] / c["max_supply"]
        if ratio >= 0.95:
            score -= 15
            reasons.append(f"almost minted out ({ratio:.0%}) (-15)")
        elif ratio < 0.10:
            score += 12
            reasons.append(f"very early, only {ratio:.0%} minted (+12)")
        elif ratio < 0.50:
            score += 8
            reasons.append(f"early, {ratio:.0%} minted (+8)")
        elif ratio < 0.90:
            score += 4
            reasons.append(f"{ratio:.0%} minted (+4)")

    dp = c["deployer_projects"]
    if c["serial_launcher"] or (dp is not None and dp >= 10):
        score -= 20
        reasons.append(f"serial launcher deployer ({dp} projects) (-20)")
    elif dp is not None and dp <= 3:
        score += 12
        reasons.append(f"fresh deployer, only {dp} project(s) (+12)")
    elif dp is not None:
        score += 4
        reasons.append(f"deployer has {dp} projects (+4)")
    else:
        score -= 4
        reasons.append("deployer history unknown (-4)")

    if c["twitter"]:
        score += 12
        reasons.append("has X presence (+12)")
    if c["source"] == "both":
        score += 8
        reasons.append("seen by MintGo + SeaDrop (+8)")
    if c["seadrop"]:
        score += 4
        reasons.append("SeaDrop contract (+4)")
    if c["max_per_wallet"]:
        score += 4
        reasons.append(f"per-wallet cap known: {c['max_per_wallet']} (+4)")
    if "year" in c["deployer_age"]:
        score += 4
        reasons.append(f"deployer wallet age {c['deployer_age']} (+4)")
    elif "month" in c["deployer_age"]:
        score += 2
        reasons.append(f"deployer wallet age {c['deployer_age']} (+2)")
    if c["seen_at"] and 0 <= now - c["seen_at"] < 3600:
        score += 4
        reasons.append("spotted in the last hour (+4)")

    return max(0, min(100, score)), reasons


def fallback_verdict(score):
    if score >= 80:
        return "👑 KING TIER — mint before the sweater party notices."
    if score >= 70:
        return "🎄 Strong pick — worth a gas-only punt."
    if score >= 55:
        return "🧦 Decent — check the X account before minting."
    if score >= 40:
        return "🦌 Meh — only if gas is basically free."
    return "💀 Slop alert — serial-launcher energy, skip."


_verdict_cache = {}


def openrouter_verdict(discovery, pick):
    """One-line LLM verdict via the OpenRouter connector, or None."""
    url = connector_url(discovery, "openrouter", "chat/completions")
    if not url:
        return None
    cache_key = (pick["contract"], pick["score"])
    if cache_key in _verdict_cache:
        return _verdict_cache[cache_key]
    prompt = (
        "You are a gloriously tacky Christmas-sweater NFT scout. In ONE short "
        f"sentence, give a verdict on this free mint: name={pick['name']!r}, "
        f"chain={pick['chain']}, score={pick['score']}/100, "
        f"reasons={'; '.join(pick['reasons'])}. Be funny, be brief.")
    status, payload = http_json(url, method="POST", timeout=15, payload={
        "model": OPENROUTER_MODEL,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 60,
    })
    verdict = None
    if status == 200 and isinstance(payload, dict):
        try:
            verdict = payload["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError, AttributeError):
            verdict = None
    if verdict:
        _verdict_cache[cache_key] = verdict
    return verdict


def build_picks(limit=TOP_N, with_llm=True):
    candidates, feed_state = fetch_candidates()
    discovery = discover_connectors()
    picks = []
    for c in candidates:
        score, reasons = score_candidate(c)
        picks.append({**c, "score": score, "reasons": reasons})
    picks.sort(key=lambda p: (p["score"], p["seen_at"] or 0), reverse=True)
    picks = picks[:limit]
    for p in picks:
        p["verdict"] = (openrouter_verdict(discovery, p) if with_llm else None) \
            or fallback_verdict(p["score"])
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "feed": feed_state,
        "candidate_count": len(candidates),
        "connector_state": discovery["state"],
        "connectors": [c["provider"] for c in discovery["connections"]],
        "picks": picks,
    }


# --------------------------------------------------------------------------- #
# Daily report + GitHub connector publishing
# --------------------------------------------------------------------------- #

def build_report(data):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    lines = [
        f"# 🎄 Early Radar Daily — {today}",
        "",
        f"Feed: `{data['feed']}` · {data['candidate_count']} candidates scanned · "
        f"connector state: **{data['connector_state']}**",
        "",
        "Top free-mint picks from the Early Radar Agent (ugly sweater edition):",
        "",
    ]
    for i, p in enumerate(data["picks"], 1):
        sample = " _(SAMPLE DATA)_" if p["sample"] else ""
        lines += [
            f"## {i}. {p['name']} — {p['score']}/100{sample}",
            f"- Chain: **{p['chain']}** · Contract: `{p['contract']}`",
            f"- Verdict: {p['verdict']}",
            f"- Why: {'; '.join(p['reasons'])}",
        ]
        if p["twitter"]:
            lines.append(f"- X: {p['twitter']}")
        lines.append("")
    lines.append("_Generated by the Early Radar Agent on a Fly.io Sprite. "
                 "Not financial advice — mint responsibly, gas only._")
    return "\n".join(lines) + "\n"


def write_local_report(markdown):
    try:
        with open(REPORT_PATH, "w", encoding="utf-8") as fh:
            fh.write(markdown)
        return REPORT_PATH
    except OSError:
        return None


def publish_report(data):
    """
    Create/update today's GitHub issue via the Sprites GitHub connector.
    Falls back to a local file with a clear state when not connected.
    """
    markdown = build_report(data)
    local_path = write_local_report(markdown)
    discovery = discover_connectors()
    base = connector_url(discovery, "github", "")
    if not base or not GITHUB_REPO:
        missing = []
        if not base:
            missing.append("GitHub connector not connected yet")
        if not GITHUB_REPO:
            missing.append("GITHUB_REPO env not set")
        return {"state": "connector_not_connected",
                "detail": "; ".join(missing)
                          + " — report saved locally instead.",
                "local_report": local_path}

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    title = f"🎄 Early Radar Daily — {today}"
    issues_url = f"{base}repos/{GITHUB_REPO}/issues"
    status, payload = http_json(f"{issues_url}?state=open&per_page=100",
                                timeout=15)
    existing = None
    if status == 200 and isinstance(payload, list):
        existing = next((i for i in payload
                         if isinstance(i, dict) and i.get("title") == title),
                        None)
    if existing:
        status, payload = http_json(
            f"{issues_url}/{existing['number']}", method="PATCH", timeout=15,
            payload={"body": markdown})
        action = "updated"
    else:
        status, payload = http_json(
            issues_url, method="POST", timeout=15,
            payload={"title": title, "body": markdown,
                     "labels": ["early-radar"]})
        action = "created"
    if status in (200, 201) and isinstance(payload, dict):
        return {"state": "published", "action": action,
                "issue_url": payload.get("html_url"),
                "local_report": local_path}
    return {"state": "publish_failed", "http_status": status,
            "detail": "GitHub connector call failed — report saved locally.",
            "local_report": local_path}


# --------------------------------------------------------------------------- #
# Ugly-sweater UI (Ugliest Sweater prize, we're coming for you)
# --------------------------------------------------------------------------- #
SWEATER_CSS = """
body{font-family:'Comic Sans MS','Comic Neue',cursive,sans-serif;margin:0;
 background:repeating-linear-gradient(45deg,#7a0c0c 0 40px,#0c5a1e 40px 80px,
 #7a0c0c 80px 120px,#f5e6c8 120px 128px);color:#fff8e7}
.wrap{max-width:880px;margin:0 auto;padding:24px 16px 64px}
.banner{background:#0c5a1e;border:6px dashed #ffd700;border-radius:18px;
 padding:20px;text-align:center;box-shadow:0 0 0 6px #7a0c0c,0 12px 30px #0009}
h1{margin:0;font-size:2.4rem;text-shadow:3px 3px 0 #7a0c0c,-2px -2px 0 #ffd700}
.king{font-size:4rem;line-height:1;animation:bob 1.6s ease-in-out infinite}
@keyframes bob{50%{transform:translateY(-8px) rotate(-3deg)}}
.marquee{overflow:hidden;white-space:nowrap;background:#ffd700;color:#7a0c0c;
 font-weight:bold;padding:6px 0;border-radius:8px;margin:16px 0}
.marquee span{display:inline-block;padding-left:100%;animation:scroll 18s linear infinite}
@keyframes scroll{to{transform:translateX(-100%)}}
.card{background:#fff8e7;color:#332211;border:5px solid #0c5a1e;border-radius:16px;
 padding:16px 18px;margin:16px 0;box-shadow:6px 6px 0 #7a0c0c}
.card:nth-child(even){border-color:#7a0c0c;box-shadow:6px 6px 0 #0c5a1e;transform:rotate(-.4deg)}
.card:nth-child(odd){transform:rotate(.4deg)}
.score{float:right;background:#7a0c0c;color:#ffd700;font-size:1.5rem;font-weight:bold;
 border-radius:50%;width:64px;height:64px;line-height:64px;text-align:center;
 border:3px dashed #ffd700}
.chain{background:#0c5a1e;color:#fff;border-radius:999px;padding:2px 10px;font-size:.85rem}
code{word-break:break-all;background:#f5e6c8;padding:1px 5px;border-radius:5px}
.verdict{font-size:1.1rem;font-weight:bold}
.state{background:#332211;border:3px dotted #ffd700;border-radius:12px;padding:12px 16px}
button{font:inherit;font-weight:bold;background:#ffd700;color:#7a0c0c;border:4px solid #7a0c0c;
 border-radius:999px;padding:10px 22px;cursor:pointer}
button:hover{background:#fff}
a{color:#0c5a1e}
.snow{position:fixed;top:-10px;color:#fff;pointer-events:none;animation:fall linear infinite}
@keyframes fall{to{transform:translateY(110vh)}}
"""


def render_ui(data):
    esc = html.escape
    if data["connector_state"] == "connected":
        conn_line = ("🔌 Sprites connectors connected: "
                     + esc(", ".join(data["connectors"]) or "none listed"))
    else:
        conn_line = ("🔌 Connector not connected yet — connect GitHub in the "
                     "Sprites dashboard to publish the daily report issue. "
                     "Until then the report is saved locally on the Sprite.")
    sample_banner = ""
    if data["feed"].startswith("sample"):
        sample_banner = ("<p class='state'>⚠️ SAMPLE DATA — the live Early "
                         "Radar feed was unreachable, showing bundled demo "
                         "candidates.</p>")
    snow = "".join(
        f"<div class='snow' style='left:{i * 7 % 100}%;"
        f"animation-duration:{6 + i % 7}s;font-size:{12 + i % 14}px'>❄</div>"
        for i in range(24))
    cards = []
    for i, p in enumerate(data["picks"], 1):
        twitter = (f" · <a href='{esc(p['twitter'])}'>X account</a>"
                   if p["twitter"] else "")
        cards.append(f"""
<article class="card">
  <div class="score">{p['score']}</div>
  <h2>#{i} {esc(p['name'])} <span class="chain">{esc(p['chain'])}</span></h2>
  <p class="verdict">{esc(p['verdict'])}</p>
  <p><code>{esc(p['contract'])}</code>{twitter}</p>
  <ul>{''.join(f'<li>{esc(r)}</li>' for r in p['reasons'])}</ul>
</article>""")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>🎄 Early Radar Agent — Ugly Sweater Edition 👑</title>
<style>{SWEATER_CSS}</style></head><body>{snow}<div class="wrap">
<header class="banner">
  <div class="king">👑🕶️💲</div>
  <h1>EARLY RADAR AGENT</h1>
  <p>Ali's personal free-mint NFT scout, wearing its ugliest sweater.<br>
  Trollface king energy. Gas-only mints. Zero API keys on this Sprite.</p>
</header>
<div class="marquee"><span>🎄 FREE MINTS 🎄 SERIAL LAUNCHERS BEWARE 🎄
{data['candidate_count']} CANDIDATES SCANNED 🎄 FEED: {esc(data['feed'])} 🎄
MERRY HACK-MAS 🎄</span></div>
{sample_banner}
<p class="state">{conn_line}<br>
📊 {data['candidate_count']} candidates scanned · generated {esc(data['generated_at'])}</p>
<p><button onclick="publish()">🎁 Publish daily report (GitHub connector)</button>
<span id="pub"></span></p>
{''.join(cards)}
<footer class="state">Endpoints: <a href="/api/picks">/api/picks</a> ·
<a href="/api/report">/api/report</a> · <a href="/health">/health</a><br>
Not financial advice. The sweater is ugly, the scoring is honest.</footer>
</div><script>
async function publish() {{
  const el = document.getElementById('pub');
  el.textContent = ' publishing…';
  const r = await fetch('/api/publish-report', {{method: 'POST'}});
  const j = await r.json();
  el.textContent = ' ' + (j.issue_url || j.detail || j.state);
}}
</script></body></html>"""


# --------------------------------------------------------------------------- #
# HTTP server
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = "EarlyRadarAgent/1.0"

    def _send(self, code, body, content_type):
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, indent=2), "application/json")

    def do_GET(self):
        path = urlparse(self.path).path
        try:
            if path == "/":
                self._send(200, render_ui(build_picks()),
                           "text/html; charset=utf-8")
            elif path == "/api/picks":
                self._json(200, build_picks())
            elif path == "/api/report":
                markdown = build_report(build_picks())
                write_local_report(markdown)
                self._send(200, markdown, "text/markdown; charset=utf-8")
            elif path == "/health":
                discovery = discover_connectors()
                self._json(200, {
                    "status": "ok",
                    "agent": "early-radar-agent",
                    "feed_url": FEED_URL,
                    "connector_state": discovery["state"],
                    "connectors": [c["provider"]
                                   for c in discovery["connections"]],
                    "github_repo_configured": bool(GITHUB_REPO),
                })
            else:
                self._json(404, {"error": "not found", "path": path})
        except Exception as exc:  # keep the sweater party alive
            self._json(500, {"error": str(exc)})

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/publish-report":
                self._json(200, publish_report(build_picks()))
            else:
                self._json(404, {"error": "not found", "path": path})
        except Exception as exc:
            self._json(500, {"error": str(exc)})

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} {fmt % args}", flush=True)


def main():
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"🎄 Early Radar Agent listening on 0.0.0.0:{PORT} "
          f"(feed: {FEED_URL})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
