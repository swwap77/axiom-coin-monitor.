import json, time, unittest
from datetime import timezone
from analysis import analyze
from store import Store

GOOD = dict(mcap=90000, liq=25000, vol24=80000, buys=120, sells=60, socials=True)
SAFE = dict(rugged=False, mintAuthority=None, freezeAuthority=None, risks=[])

class T(unittest.TestCase):
    def test_filters(self):
        self.assertEqual(analyze(GOOD, SAFE)[0], "important")
        self.assertEqual(analyze(GOOD, None)[0], "unverified")
        self.assertEqual(analyze(GOOD, {**SAFE, "mintAuthority": "x"})[0], "rejected")
        self.assertEqual(analyze({}, SAFE)[0], "tracking")

    def test_dedup_and_missing_data(self):
        s = Store(":memory:")
        s.add("m", "A", "A", "c"); s.add("m", "A", "A", "c")
        self.assertEqual(s.count("creator", "c"), 1)
        s.update("m", important=1, score=70, reasons="[]", flags="[]", updated=time.time())
        self.assertIn("Liquidity: not available", s.report(s.pending(), 0, timezone.utc))
        s.update("m", reported=1)
        self.assertEqual(s.pending(), [])

import asyncio, os, shutil, subprocess, sys, tempfile, types
from datetime import datetime
from zoneinfo import ZoneInfo
os.environ["DB_PATH"] = ":memory:"
import app
sys.modules.setdefault("aiohttp", types.SimpleNamespace(FormData=lambda d: types.SimpleNamespace(add_field=lambda *a, **k: k and None)))

class R:
    status = 200
    def __init__(s, d=None): s.d = d
    async def __aenter__(s): return s
    async def __aexit__(s, *a): pass
    def raise_for_status(s): pass
    async def json(s): return s.d

class WS(R):
    sent = False
    async def send_json(s, d): pass
    async def receive(s, timeout):
        if s.sent: await asyncio.sleep(timeout); raise asyncio.TimeoutError
        s.sent = True
        return types.SimpleNamespace(json=lambda: {"mint": "S", "txType": "create", "symbol": "S"})

class Http:
    posts = 0
    def ws_connect(s, *a, **k): return WS()
    async def post(s, url, **k):
        s.posts += url.endswith("sendDocument"); return R()
    def get(s, url):
        if "geckoterminal" in url:
            return R({"data": [{"attributes": {"name": "M / SOL", "pool_created_at": datetime.now(ZoneInfo("UTC")).isoformat()},
                               "relationships": {"base_token": {"data": {"id": "solana_M"}}}}]})
        if "rugcheck" in url: return R({"rugged": False, "mintAuthority": None, "freezeAuthority": None, "risks": []})
        return R([{"baseToken": {"address": "M"}, "marketCap": 90000, "liquidity": {"usd": 25000}, "volume": {"h24": 80000},
                   "txns": {"h1": {"buys": 120, "sells": 60}}, "info": {"socials": [1]}}])

class Pipeline(unittest.TestCase):
    def test_schedule_across_dst(self):
        for month, hour in ((7, 5), (12, 6)):
            now = datetime(2026, month, 1, hour, tzinfo=ZoneInfo("UTC")).astimezone(app.TZ)
            self.assertTrue(app.report_due(now, "08:00", None))
            self.assertFalse(app.report_due(now, "08:00", str(now.date())))
            self.assertFalse(app.report_due(now.replace(hour=7, minute=59), "08:00", None))

    def test_run_reports_each_coin_once(self):
        app.db, http = Store(":memory:"), Http()
        app.db.meta("since", time.time()); seen = []
        real = app.db.report
        app.db.report = lambda rows, *a: seen.append([r["mint"] for r in rows]) or real(rows, *a)
        for _ in range(3):
            app.db.meta("day", "")
            os.environ["REPORT_TIME"] = "00:00"
            self.assertTrue(asyncio.run(app.run_once(http, listen=.05, pause=0)))
        self.assertEqual(seen, [[], ["M"], []])
        self.assertEqual(app.db.count("mint", "M"), 1)

    @unittest.skipIf(os.name == "nt" or not shutil.which("git"), "needs Linux git/bash")
    def test_state_survives_between_runners(self):
        with tempfile.TemporaryDirectory() as d:
            sh = lambda *a, cwd=d: subprocess.run(a, cwd=cwd, check=True, capture_output=True)
            sh("git", "init", "-q", "--bare", "origin.git")
            script = os.path.abspath("state.sh")
            for name in ("one", "two", "three"):
                sh("git", "clone", "-q", "origin.git", name)
                w = os.path.join(d, name)
                sh("bash", script, "restore", cwd=w)
                s = Store(os.path.join(w, "data", "coins.db"))
                s.add(name, "n", "s", None); n = s.run("SELECT COUNT(*) FROM coins")[0][0]; s.db.close()
                sh("bash", script, "save", cwd=w)
            self.assertEqual(n, 3)
            sh("git", "remote", "set-url", "origin", "/nonexistent", cwd=w)
            self.assertRaises(subprocess.CalledProcessError, sh, "bash", script, "restore", cwd=w)

unittest.main()
