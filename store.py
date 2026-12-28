import json, sqlite3, time
from datetime import datetime

COLS = """mint TEXT PRIMARY KEY, name TEXT, symbol TEXT, creator TEXT, seen REAL, status TEXT DEFAULT 'tracking',
 score INT, reasons TEXT, flags TEXT, mcap REAL, liq REAL, vol24 REAL, price REAL, ch1 REAL, dex TEXT, pair TEXT,
 updated REAL, peak REAL, important INT DEFAULT 0, reported INT DEFAULT 0, next_check REAL, rug TEXT, rug_at REAL, src TEXT"""

class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path); self.db.row_factory = sqlite3.Row
        self.db.executescript(f"""
          CREATE TABLE IF NOT EXISTS coins({COLS});
          CREATE INDEX IF NOT EXISTS due ON coins(next_check);
          CREATE INDEX IF NOT EXISTS cr ON coins(creator);
          CREATE INDEX IF NOT EXISTS sy ON coins(symbol);
          CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
          CREATE TABLE IF NOT EXISTS gaps(start REAL, stop REAL, why TEXT);""")

    def run(self, sql, *a):
        with self.db: return self.db.execute(sql, a).fetchall()

    def add(self, mint, name, symbol, creator, born=None, src="stream"):
        clean = lambda s: " ".join(str(s or "?").split())[:40]
        self.run("INSERT OR IGNORE INTO coins(mint,name,symbol,creator,seen,next_check,src) VALUES(?,?,?,?,?,?,?)",
                 mint, clean(name), clean(symbol), creator, born or time.time(), time.time() + (60 if src == "stream" else 0), src)

    def update(self, mint, **kw):
        self.run(f"UPDATE coins SET {','.join(k + '=?' for k in kw)} WHERE mint=?", *kw.values(), mint)

    def count(self, col, val):
        return self.run(f"SELECT COUNT(*) FROM coins WHERE {col}=?", val)[0][0] if val else 1

    def meta(self, k, v=None):
        if v is not None: self.run("REPLACE INTO meta VALUES(?,?)", k, str(v))
        r = self.run("SELECT v FROM meta WHERE k=?", k)
        return r[0][0] if r else None

    def pending(self):
        return self.run("SELECT * FROM coins WHERE important=1 AND reported=0 ORDER BY score DESC")

    def report(self, rows, since, tz):
        t = lambda x: datetime.fromtimestamp(x, tz).strftime("%d %b %H:%M")
        usd = lambda x: "not available" if x is None else f"${x:,.0f}"
        total = self.run("SELECT COUNT(*) FROM coins WHERE seen>=?", since)[0][0]
        out = [f"OVERNIGHT REPORT  {t(since)} to {t(time.time())}",
               f"Coins detected: {total} | New candidates: {len(rows)}", ""]
        out += [f"Live stream listened: {float(self.meta('listened') or 0) / 60:.0f} min. Other launches appear only if recovery found them.", ""]
        gaps = self.run("SELECT * FROM gaps WHERE stop>=?", since)
        if gaps:
            out += ["COVERAGE GAPS (launches may be missing):"] + [f"  {t(g['start'])} to {t(g['stop'])}: {g['why']}" for g in gaps] + [""]
        for i, c in enumerate(rows, 1):
            status = {"rejected": "NOW FAILS SAFETY FILTER", "tracking": "faded below thresholds"}.get(c["status"], c["status"])
            out += [f"{i}. {c['name']} ({c['symbol']})  score {c['score']}/100  [{status}]",
                    f"   {'Pool created (recovered later)' if c['src'] == 'backfill' else 'Launched (first seen)'}: {t(c['seen'])}",
                    f"   Market cap: {usd(c['mcap'])} (peak seen {usd(c['peak'])})",
                    f"   Liquidity: {usd(c['liq'])} | 24h volume: {usd(c['vol24'])}",
                    f"   1h price change: {'not available' if c['ch1'] is None else str(c['ch1']) + '%'} | data as of {t(c['updated'])}",
                    f"   Why research: {'; '.join(json.loads(c['reasons'])) or 'no longer qualifies'}",
                    f"   Red flags: {'; '.join(json.loads(c['flags'])) or 'none detected (not proof of safety)'}",
                    f"   Mint: {c['mint']}",
                    f"   https://dexscreener.com/solana/{c['mint']}"]
            if c["pair"]: out.append(f"   https://axiom.trade/meme/{c['pair']}")
            out.append("")
        if not rows: out.append("No coin met the thresholds.")
        out.append("Automated screening, not financial advice.")
        return "\n".join(out)
