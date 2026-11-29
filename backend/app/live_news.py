"""Get live news from Finnhub and add it to our corpus.

Steps:
1. Ask Finnhub for news (general news + news for each stock in the watchlist)
2. Turn each article into a row that looks like the rows ingest.py makes
3. Skip articles we already have
4. Embed the new articles and add them to ChromaDB and corpus.parquet

Important: the Chroma ids are the row numbers of corpus.parquet (see deps.py).
So new articles are only ever added to the END of the table. That way all the
old ids stay correct and the search code does not need to change.
"""

import time
import os
import tempfile
from urllib.parse import urlsplit
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

from . import config, deps

FINNHUB_URL = "https://finnhub.io/api/v1"
COLUMNS = ["text", "title", "publisher", "published_utc", "article_url"]


def ask_finnhub(path, params):
    """Call one Finnhub endpoint and return the JSON (a list of articles)."""
    if not config.FINNHUB_API_KEY:
        raise RuntimeError("FINNHUB_API_KEY is not set. Put it in backend/.env")

    for attempt in range(3):
        response = requests.get(
            f"{FINNHUB_URL}/{path}",
            params=params,
            headers={"X-Finnhub-Token": config.FINNHUB_API_KEY},
            timeout=30,
        )
        if response.status_code == 429:
            # too many requests: wait a bit and try again
            time.sleep(5 * (attempt + 1))
            continue
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list):
            raise RuntimeError("Unexpected Finnhub response")
        return payload
    raise RuntimeError("Finnhub rate limit hit, try again in a minute")


def to_row(article):
    """Turn one Finnhub article into one corpus row (or None if it is unusable)."""
    if not isinstance(article, dict):
        return None
    title = str(article.get("headline") or "").strip()
    url = str(article.get("url") or "").strip()
    timestamp = article.get("datetime")
    if not title or not url or not timestamp:
        return None

    try:
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return None
        published = str(pd.Timestamp(int(timestamp), unit="s", tz="UTC"))
    except (ValueError, TypeError, OverflowError):
        return None
    summary = str(article.get("summary") or "").strip()
    # same format ingest.py uses: str() of a UTC timestamp
    return {
        "text": title + " " + summary,
        "title": title,
        "publisher": str(article.get("source") or "Unknown"),
        "published_utc": published,
        "article_url": url,
    }


def remove_duplicates(rows, old_urls, old_titles):
    """Keep only the rows whose url and title we have not seen before."""
    seen_urls = set(old_urls)
    seen_titles = {str(t).strip().casefold() for t in old_titles}
    new_rows = []
    for row in rows:
        title = row["title"].strip().casefold()
        if row["article_url"] in seen_urls or title in seen_titles:
            continue
        seen_urls.add(row["article_url"])
        seen_titles.add(title)
        new_rows.append(row)
    return new_rows


def get_articles(symbols, days):
    """Download the raw articles from Finnhub."""
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days)

    articles = ask_finnhub("news", {"category": "general"})
    for symbol in symbols:
        articles += ask_finnhub(
            "company-news",
            {"symbol": symbol, "from": start.isoformat(), "to": today.isoformat()},
        )
        time.sleep(1)  # the free plan allows about 60 calls per minute
    return articles


def refresh_news(days=3, symbols=None, dry_run=False):
    """Fetch new articles and add them to the search index.

    Returns how many new articles were found (and added, unless dry_run).
    """
    if symbols is None:
        symbols = config.FINNHUB_SYMBOLS

    corpus = pd.read_parquet(config.CORPUS_PATH)

    rows = [to_row(a) for a in get_articles(symbols, days)]
    rows = [r for r in rows if r is not None]
    new_rows = remove_duplicates(rows, corpus["article_url"], corpus["title"].str.lower())
    print(f"Fetched {len(rows)} articles, {len(new_rows)} are new")

    if dry_run or not new_rows:
        return len(new_rows)

    new_df = pd.DataFrame(new_rows, columns=COLUMNS)

    # the new ids continue after the last row that is already in the corpus
    first_id = len(corpus)
    ids = [str(first_id + i) for i in range(len(new_df))]

    # same encode settings as ingest.py
    embeddings = deps.get_embedder().encode(
        new_df["text"].tolist(),
        batch_size=config.ENCODE_BATCH,
        convert_to_numpy=True,
    )
    metadatas = new_df[["title", "publisher", "published_utc", "article_url"]].to_dict("records")

    collection = deps.get_collection()
    if collection.count() != len(corpus):
        raise RuntimeError("Index and corpus counts differ; repair before refreshing")
    # Stage the parquet write before modifying Chroma. Roll back appended IDs
    # on ordinary exceptions. A process crash still requires manual recovery.
    fd, temporary = tempfile.mkstemp(suffix=".parquet", dir=config.CORPUS_PATH.parent)
    os.close(fd)
    attempted = []
    try:
        pd.concat([corpus, new_df], ignore_index=True).to_parquet(temporary, index=False)
        for start in range(0, len(ids), config.UPSERT_BATCH):
            end = start + config.UPSERT_BATCH
            attempted.extend(ids[start:end])
            collection.upsert(ids=ids[start:end], documents=new_df["text"].tolist()[start:end],
                              embeddings=embeddings[start:end].tolist(), metadatas=metadatas[start:end])
        os.replace(temporary, config.CORPUS_PATH)
    except Exception:
        if attempted:
            collection.delete(ids=attempted)
        raise
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    # the API remembers the old corpus and BM25 index, so make it rebuild them
    for cached in (deps.get_corpus, deps.get_texts, deps.get_bm25, deps.get_corpus_span):
        cached.cache_clear()

    return len(new_df)
