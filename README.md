# ProfNITT Backtest Lab

A local NIFTY 50 research dashboard. The site loads market prices through Yahoo Finance, runs strategies in the original quantitative engine, and stores completed results in SQLite. The optional research assistant uses Gemini through LangChain.

## Run on localhost port 3000

Use Python 3.11 or newer. The ZIP includes the built frontend.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python backend/app.py
```

On Windows PowerShell, activate the environment with `.\.venv\Scripts\Activate.ps1`. Keep the server running and open <http://localhost:3000>. Set `PORT` in your shell or in `backend/.env` to change the port.

## Run a strategy

Use the **Strategy editor** to enter and validate a formula. The starter expression is `rank(momentum_20)`. Choose dates and portfolio settings, then select **Run backtest**. The first run fetches the requested market history and may take a minute. Charts appear when the run finishes. Find completed runs in **Run history**, compare up to four, or export their daily series and configuration from the dashboard.


## Development

The dashboard uses React and Vite. With Node.js 20.19 or newer on the 20.x line, or 22.12 or newer, run the backend as shown above. In a second terminal, run:

```bash
cd frontend
npm ci
npm run dev
```

Vite proxies the API to port 3000. Set `VITE_PROXY_TARGET` for a custom backend port. Run `npm run build` to rebuild the bundled frontend.

The queued API accepts `POST /api/runs`, `GET /api/runs/<id>`, and `POST /api/runs/<id>/cancel`. The synchronous `POST /api/backtest` remains available. Run snapshots live in `backend/storage/backtests.sqlite3` and market history is cached in `backend/data_cache/`. Set `BACKTEST_STORAGE_DIR` to relocate snapshots. The server uses a single local worker with room for eight outstanding jobs.

The uploaded notebook and product notes document the original engine and development history. This README describes the current web app.
