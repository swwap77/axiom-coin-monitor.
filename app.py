import asyncio, json, logging, os, time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from analysis import analyze
from store import Store

log = logging.getLogger("bot")
TOKEN, CHAT = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
TZ = ZoneInfo(os.getenv("TZ_NAME", "Europe/Chisinau"))
os.makedirs("data", exist_ok=True)
db = Store(os.getenv("DB_PATH", "data/coins.db"))
last_ok = {"launch stream": time.time(), "DexScreener": time.time(), "RugCheck": time.time()}

async def send(http, text, document=None):
    url = f"https://api.telegram.org/bot{TOKEN}/"
    try:
        if document:
            import aiohttp
            form = aiohttp.FormData({"chat_id": CHAT, "caption": text})
            form.add_field("document", document.encode(), filename="report.txt")
            r = await http.post(url + "sendDocument", data=form)
        else:
            r = await http.post(url + "sendMessage", json={"chat_id": CHAT, "text": text[:4000]})
        async with r:
            if r.status == 200: return True
            log.error("Telegram HTTP %s", r.status)
    except Exception as e:
        log.error("Telegram failed: %s", type(e).__name__)  # never log the token URL
    return False

async def get(http, url):
    async with http.get(url) as r:
        r.raise_for_status(); return await r.json()

async def collect(http, seconds):
    got, end = 0, time.time() + seconds
    while time.time() < end:
        up = None
        try:
            async with http.ws_connect("wss://pumpportal.fun/api/data", heartbeat=30) as ws:
                await ws.send_json({"method": "subscribeNewToken"}); up = time.time()
                while (left := end - time.time()) > 0:
                    try: d = (await ws.receive(timeout=left)).json()
                    except asyncio.TimeoutError: break
                    if d.get("mint") and d.get("txType") == "create":
                        db.add(d["mint"], d.get("name"), d.get("symbol"), d.get("traderPublicKey")); got += 1
        except Exception as e:
            log.warning("stream: %s", type(e).__name__); await asyncio.sleep(min(3, max(0, end - time.time())))
        if up: db.meta("listened", float(db.meta("listened") or 0) + time.time() - up)
    log.info("stream launches: %d", got)
    return got

GT = "https://api.geckoterminal.com/api/v2/networks/solana/"
PAGES = [f"new_pools?page={i}" for i in range(1, 7)] + ["trending_pools?page=1", "trending_pools?page=2"] \
    + [f"pools?sort=h24_volume_usd_desc&page={i}" for i in range(1, 5)]
IGNORE = {"So11111111111111111111111111111111111111112", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
          "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"}

async def backfill(http, pause=6):
    ok = 0
    for path in PAGES:
        try:
            for p in (await get(http, GT + path))["data"]:
                a = p["attributes"]
                mint = p["relationships"]["base_token"]["data"]["id"].split("_", 1)[1]
                born = datetime.fromisoformat(a["pool_created_at"].replace("Z", "+00:00")).timestamp()
                if mint not in IGNORE and time.time() - born < 86400:
                    sym = a["name"].split(" / ")[0]
                    db.add(mint, sym, sym, None, born, "backfill")
            ok += 1
        except Exception as e:
            log.warning("backfill %s: %s", path, type(e).__name__)
        await asyncio.sleep(pause)
    return ok

def parse(p):
    g = lambda a, b: (p.get(a) or {}).get(b)
    return dict(mcap=p.get("marketCap"), liq=g("liquidity", "usd"), vol24=g("volume", "h24"),
                price=float(p["priceUsd"]) if p.get("priceUsd") else None, ch1=g("priceChange", "h1"),
                dex=p.get("dexId"), pair=p.get("pairAddress"),
                buys=(g("txns", "h1") or {}).get("buys"), sells=(g("txns", "h1") or {}).get("sells"),
                socials=bool(g("info", "socials") or g("info", "websites")))

async def check(http, coins):
    ids = ",".join(c["mint"] for c in coins)
    pairs = await get(http, f"https://api.dexscreener.com/tokens/v1/solana/{ids}")
    last_ok["DexScreener"] = time.time()
    best = {}
    for p in pairs:
        k = p["baseToken"]["address"]
        rank = lambda x: ((x.get("liquidity") or {}).get("usd") or 0, (x.get("volume") or {}).get("h24") or 0)
        if k not in best or rank(p) > rank(best[k]): best[k] = p
    for c in coins:
        now = time.time(); age = now - c["seen"]
        nxt = None if age > 86400 else now + (120 if age < 3600 else 600 if age < 21600 else 1800)
        if c["mint"] not in best:
            db.update(c["mint"], next_check=nxt); continue
        m = parse(best[c["mint"]])
        counts = (db.count("creator", c["creator"]), db.count("symbol", c["symbol"]))
        rug = json.loads(c["rug"]) if c["rug"] and now - c["rug_at"] < 900 else None
        rug_at = c["rug_at"]
        # Only spend RugCheck requests on coins that could qualify.
        if rug is None and analyze(m, None, *counts)[0] == "unverified":
            try:
                raw = await get(http, f"https://api.rugcheck.xyz/v1/tokens/{c['mint']}/report")
                if "mintAuthority" not in raw: raise ValueError("unexpected RugCheck response")
                rug = {k: raw.get(k) for k in ("rugged", "mintAuthority", "freezeAuthority", "risks")}
                rug_at = last_ok["RugCheck"] = time.time()
                await asyncio.sleep(1)
            except Exception as e:
                log.warning("rugcheck: %r", e)
                nxt = now + 120
        status, score, reasons, flags = analyze(m, rug, *counts)
        db.update(c["mint"], status=status, score=score, reasons=json.dumps(reasons), flags=json.dumps(flags),
                  updated=now, next_check=nxt, rug=json.dumps(rug) if rug else c["rug"], rug_at=rug_at,
                  peak=max(filter(None, [c["peak"], m["mcap"]]), default=None),
                  important=int(c["important"] or status in ("important", "unverified")),
                  **{k: m[k] for k in ("mcap", "liq", "vol24", "price", "ch1", "dex", "pair")})

async def make_report(http):
    since = float(db.meta("since") or time.time() - 86400)
    end = time.time()
    rows = db.pending()
    for i in range(0, len(rows), 30):  # refresh so "current" values are current
        try: await check(http, rows[i:i + 30])
        except Exception as e: log.warning("refresh: %r", e)
    mints = {r["mint"] for r in rows}
    rows = [r for r in db.pending() if r["mint"] in mints]
    text = db.report(rows, since, TZ)
    if not await send(http, f"Morning report: {len(rows)} candidates", text): return False
    for r in rows: db.update(r["mint"], reported=1)
    db.meta("since", end); db.meta("listened", 0)
    return True

def report_due(now, at, last_day):
    return (now.hour, now.minute) >= tuple(map(int, at.split(":"))) and last_day != str(now.date())

async def run_once(http, listen=240, pause=6):
    now, ok, problems = time.time(), True, []
    at = os.getenv("REPORT_TIME", "08:00")
    if not db.meta("since"):
        db.meta("since", now); local = datetime.now(TZ)
        if report_due(local, at, None): db.meta("day", local.date())
        ok = await send(http, "Monitor: first run started")
    alive = db.meta("alive")
    if alive and now - float(alive) > 2700:
        db.run("INSERT INTO gaps VALUES(?,?,?)", float(alive), now, "no scheduled runs")
        await send(http, f"Warning: no bot runs for {int(now - float(alive)) // 60} min; launches may be missing")
    if report_due(datetime.now(TZ), at, db.meta("day")):
        if await make_report(http): db.meta("day", datetime.now(TZ).date())
        else: ok = False
    if not await collect(http, listen): problems.append("PumpPortal returned no launches")
    if not await backfill(http, pause): problems.append("GeckoTerminal recovery failed")
    db.run("UPDATE coins SET next_check=NULL WHERE important=0 AND seen<? AND COALESCE(mcap,0)<10000", time.time() - 21600)
    due = db.run("SELECT * FROM coins WHERE next_check<=? ORDER BY important DESC, next_check", time.time())
    start, good, bad, done = time.time(), 0, 0, 0
    for i in range(0, len(due), 30):
        if time.time() - start > 240: break
        try: await check(http, due[i:i + 30]); good += 1
        except Exception as e: log.warning("market data: %s", type(e).__name__); bad += 1
        done = i + 30
        await asyncio.sleep(.5)
    log.info("checked %d of %d due coins", min(done, len(due)), len(due))
    if bad > good: problems.append("DexScreener failing")
    if db.run("SELECT 1 FROM coins WHERE status='unverified' AND updated>=?", start): problems.append("RugCheck failing for some coins")
    state = "; ".join(problems)
    if state != (db.meta("problems") or ""):
        if await send(http, f"ALERT: {state}" if state else "Recovered: data sources OK"): db.meta("problems", state)
    db.run("DELETE FROM coins WHERE important=0 AND seen<?", time.time() - 172800)
    db.run("DELETE FROM gaps WHERE stop<?", time.time() - 604800)
    db.db.execute("VACUUM")
    db.meta("alive", time.time())
    hb = os.getenv("HEARTBEAT_URL")
    if hb and ok and not problems:
        try:
            async with http.get(hb) as r: r.raise_for_status()
        except Exception as e: log.warning("heartbeat: %s", type(e).__name__)
    return ok

async def main():
    if not (TOKEN and CHAT): raise SystemExit("Set the TELEGRAM_TOKEN and TELEGRAM_CHAT_ID secrets")
    import aiohttp
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as http:
        if not await run_once(http): raise SystemExit("Telegram delivery failed")

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(main())
