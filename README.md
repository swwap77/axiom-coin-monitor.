# Solana new-coin monitor on GitHub Actions

Status: tested offline with simulated data sources. Not yet tested against the live services or on GitHub.

## Install (Windows 11)
1. In PowerShell: `winget install Git.Git Python.Python.3.12`, then reopen PowerShell.
2. Telegram: create a bot with @BotFather (`/newbot`). Send your bot a message, open
   `https://api.telegram.org/bot<TOKEN>/getUpdates` and note `chat.id`.
3. On github.com create a new **public**, empty repository (no README).
4. Extract the ZIP, open PowerShell in that folder:
   ```
   git init -b main
   git add .
   git commit -m "Coin monitor"
   git remote add origin https://github.com/YOURNAME/YOURREPO.git
   git push -u origin main
   ```
5. Repository Settings > Secrets and variables > Actions > New repository secret:
   `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, and optionally `HEARTBEAT_URL` (step 8).
6. Settings > Actions > General > Workflow permissions: Read and write.
7. Actions tab > monitor > Run workflow. Expect a "first run started" message and a green run.
8. Recommended: at healthchecks.io create a check (period 15 min, grace 30 min) and add its ping URL as the secret.
   It also alerts when a data source has problems, because the bot then skips the ping.

## Reliable timing (free, strongly recommended)
GitHub's own schedule can be hours late or skip runs. Trigger the workflow from cron-job.org instead:
1. GitHub > Settings > Developer settings > Fine-grained tokens: this repository only, permission **Actions: Read and write**. Note the expiry date.
2. cron-job.org: create a job every 15 minutes (include 08:00, time zone Europe/Chisinau):
   - URL: `https://api.github.com/repos/YOURNAME/YOURREPO/actions/workflows/monitor.yml/dispatches`
   - Method POST, body `{"ref":"main"}`
   - Headers: `Authorization: Bearer YOUR_TOKEN`, `Accept: application/vnd.github+json`
3. The report goes out on the first run at or after 08:00.

## How it works
Each run: sends the report if due, listens to PumpPortal for 4 minutes, recovers pools from GeckoTerminal
(new, trending, highest volume), checks DexScreener and RugCheck, saves the database to the `bot-state` branch.

## Limits
- **Not every launch is captured.** PumpPortal has no replay, and recovery only sees the pools GeckoTerminal lists.
  A recovered "pool created" time can be later than the token's launch.
- Public repo: your code and coin database are visible; secrets are not. A private repo's free minutes are too few for this frequency.
- GitHub restricts using Actions for work unrelated to the repository's software. A frequent monitoring job may be
  judged as that and disabled. Read GitHub's Actions terms before relying on it.
- GitHub disables schedules in public repos after 60 days without activity. Re-enable in the Actions tab.
- If a report is sent but saving state then fails, it can be sent twice.
- Automated screening, not financial advice.

## Test
`pip install -r requirements.txt` then `python test_bot.py` (the persistence test is skipped on Windows and runs on GitHub).
