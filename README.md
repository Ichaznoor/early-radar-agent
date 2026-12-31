# 🎄 Early Radar Agent — Ugly Sweater Edition 👑

A personal free-mint NFT scout agent for **Fly.io Hack-mas 2026**, built around
a real daily workflow: hunting early free-mint NFT projects before they fill up.

The agent runs on a Fly.io **Sprite**, reads the public
[Early Radar](https://early-radar.go.altare.global/) feed (a 24/7 scanner
covering Robinhood Chain, Ethereum, BNB Chain and Ink), scores every free-mint
candidate, and serves the top picks in a gloriously tacky ugly-sweater web UI —
trollface king energy, Comic Sans, falling snow, the works. It is gunning for
the Grand Prize and, honestly, especially for **Ugliest Sweater**.

## What it does

- **Fetches** `https://early-radar.go.altare.global/api/candidates`
  (fallback: `/api/projects.json`; if both are unreachable it serves bundled
  sample data, clearly labeled as SAMPLE in the UI, API and report).
- **Scores** each candidate 0–100 with human-readable reasons:
  - free mint, known max supply, known minted count
  - minted ratio (very early = good, almost minted out = bad)
  - deployer project count — **serial launchers get a heavy penalty**
  - X/Twitter presence, MintGo + SeaDrop cross-confirmation, SeaDrop contract
  - per-wallet cap known, deployer wallet age, spotted in the last hour
- **Verdicts**: one funny line per pick. If an **OpenRouter connector** is
  connected, the verdict is generated through the Sprites gateway; otherwise a
  deterministic fallback verdict is used.
- **Daily report**: renders a Markdown report and, via the **GitHub
  connector**, creates or updates a daily GitHub issue
  (`🎄 Early Radar Daily — YYYY-MM-DD`) in the repo from `GITHUB_REPO`.
  If the connector isn't connected yet, it says so plainly
  (`connector_not_connected`) and saves the report to a local file instead.

### Endpoints

| Route | What |
|---|---|
| `GET /` | Ugly-sweater UI with top picks and reasons |
| `GET /api/picks` | JSON: picks, scores, reasons, verdicts, feed + connector state |
| `GET /api/report` | Markdown daily report (also saved locally) |
| `POST /api/publish-report` | Publish/update the GitHub issue via the connector |
| `GET /health` | Status, feed URL, connector state |

## Sprites connectors (no keys on the Sprite)

All third-party calls go through the Sprites connector gateway — the agent
never sees or stores an API key, and sends **no `Authorization` header**; the
gateway injects credentials server-side:

- Sprites 2: `http://sprite.internal/v1/gateway/<provider>/<connection_id>/<path>`
- Sprites 1: `https://api.sprites.dev/v1/gateway/<provider>/<connection_id>/<path>`

On each request the agent discovers connected connectors via the gateway list
endpoint (Sprites 2 first, then Sprites 1; result cached for 60s), then calls
e.g. `…/gateway/github/<connection_id>/repos/<owner>/<name>/issues`.
Set `CONNECTOR_GATEWAY_URL` to override the gateway base if needed.

### Connector setup steps

1. In the **Sprites dashboard**, open **Connectors**.
2. Connect **GitHub** and complete the GitHub OAuth flow.
3. **Grant the connector access to this Sprite.**
4. (Optional, for LLM verdicts) also connect **OpenRouter** the same way.
5. Set env on the Sprite: `GITHUB_REPO=owner/name` — a repo the connected
   GitHub account can write issues to.
6. Open the agent UI and hit **“🎁 Publish daily report”**, or
   `curl -X POST http://localhost:8080/api/publish-report`.
   Today's issue is created, or updated if it already exists.

Until step 3 is done, `/health` and the UI show
`connector_state: not_connected` and reports are saved to `daily-report.md`
next to `agent.py` — nothing breaks, it just waits for its connector.

## How it runs on a Sprite

Pure Python 3 stdlib, single file, no dependencies to install:

```bash
# on the Sprite
export GITHUB_REPO=yourname/early-radar-reports   # optional until connector is live
python3 agent.py            # binds 0.0.0.0:$PORT (default 8080)
```

Expose the Sprite's HTTP port / public URL as per the Sprites dashboard, and
the ugly sweater is live. Configuration is env-only:

| Env | Default | Purpose |
|---|---|---|
| `PORT` | `8080` | HTTP port |
| `FEED_URL` | Early Radar `/api/candidates` | Primary feed |
| `FEED_FALLBACK_URL` | Early Radar `/api/projects.json` | Fallback feed |
| `GITHUB_REPO` | _(unset)_ | `owner/name` for the daily report issue |
| `CONNECTOR_GATEWAY_URL` | _(auto-discover)_ | Override gateway base |
| `OPENROUTER_MODEL` | `openrouter/free` | Model for LLM verdicts |
| `REPORT_PATH` | `./daily-report.md` | Local report fallback path |
| `TOP_N` | `10` | How many picks to show |

## Run locally

```bash
cd hackmas-early-radar-agent
python3 agent.py
# open http://localhost:8080
curl localhost:8080/health
curl localhost:8080/api/picks
curl localhost:8080/api/report
curl -X POST localhost:8080/api/publish-report   # local-file fallback, no connector locally
```

## Submission description (draft)

> Early Radar Agent is my personal free-mint NFT scout living on a Fly.io
> Sprite: it reads my 24/7 Early Radar scanner feed across four chains, scores
> every free-mint candidate (supply, minted ratio, deployer history,
> serial-launcher penalties, X presence), and serves the top picks in a
> gloriously tacky ugly-sweater UI. Through Sprites connectors it publishes a
> daily report issue to GitHub and can ask OpenRouter for one-line verdicts —
> with every API key kept off the Sprite, and graceful local fallbacks when a
> connector isn't connected yet.

## Demo script outline (60–90 seconds)

1. **Hook (0:00)** — “I hunt free NFT mints every day. This is my scout,
   and yes, the sweater is load-bearing.” Show the UI, snow falling.
2. **Live data (0:10)** — Point at the marquee: real candidate count from the
   live Early Radar feed across Robinhood/Ethereum/BNB/Ink. Open the top pick,
   read its score reasons out loud — especially a serial-launcher penalty.
3. **The connector (0:35)** — Show `/health`: connector connected, no keys on
   the Sprite. Click **Publish daily report**; cut to the GitHub issue that
   just appeared/updated via the gateway.
4. **Verdicts (0:55)** — Show an OpenRouter-generated one-liner vs. the
   deterministic fallback; mention both go through the gateway / degrade
   gracefully.
5. **Close (1:10)** — “Grand Prize would be lovely. Ugliest Sweater?
   Inevitable.” Trollface king. End card with the Sprite URL.

## Notes

- No secrets in this repo, by design: connector credentials live in the
  Sprites gateway, never on the Sprite.
- Scoring is deterministic and explainable; the LLM only writes the jokes.
- Not financial advice — mint responsibly, gas only. 🎄
