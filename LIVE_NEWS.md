# Live news integration

The Refresh live news button pulls Finnhub general and watchlist company news into the existing search corpus. It is manual refresh, not streaming; ranking is still relevance-based, not newest-first.

1. Install backend requirements and run `python ingest.py` only if the historical corpus has not been built. Re-running ingest replaces the index, including live articles.
2. Put `FINNHUB_API_KEY=your_key` in `backend/.env` (never commit it). Optionally set `FINNHUB_SYMBOLS` to comma-separated stock symbols.
3. Start the backend with `uvicorn app.main:app --reload --port 8000` from backend and the frontend with `npm install` then `npm run dev` from frontend.
4. Click Refresh live news or run `curl -X POST http://localhost:8000/news/refresh`. Expect `{"added": N}`. Check `/health` and search for a recently fetched headline in all three retrieval modes. A second immediate refresh should return 429.
5. Use one API worker, and do not run ingest while the API is serving. The process-local lock and cooldown are not distributed. If interrupted during a write, verify corpus and index consistency before restarting refresh. This is a local-development endpoint; add authentication and shared rate limiting before public deployment. Back up the corpus and index before changing them.

The overlay was reviewed against the public repository's retrieval dependencies and ingest schema, but the full clone and live service were unavailable in the review environment. Run the frontend build and integration checks locally.
