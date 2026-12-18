import os
import re
import secrets
import string
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, RedirectResponse
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import BaseModel, Field

DATABASE_URL = os.environ.get("DATABASE_URL", "")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set")

POOL_MIN = int(os.getenv("POOL_MIN", "1"))
POOL_MAX = int(os.getenv("POOL_MAX", "5"))
ENABLE_DOCS = os.getenv("ENABLE_DOCS") == "1"

ALPHABET = string.ascii_letters + string.digits
CODE_LEN = 7
CODE_RE = re.compile(r"[A-Za-z0-9]{6,12}")
MAX_URL_LEN = 2048

# open=False: the app starts even if the database is down; /readyz reports it.
pool = ConnectionPool(
    DATABASE_URL,
    min_size=POOL_MIN,
    max_size=POOL_MAX,
    timeout=3,
    kwargs={"connect_timeout": 3},
    check=ConnectionPool.check_connection,
    open=False,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=False)
    try:
        yield
    finally:
        pool.close()


app = FastAPI(
    title="shortener",
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_DOCS else None,
    redoc_url=None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)


class ShortenRequest(BaseModel):
    url: str = Field(min_length=1, max_length=MAX_URL_LEN)


def validate_url(raw: str) -> str:
    url = raw.strip()
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        raise HTTPException(422, "url must not contain whitespace or control characters")
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises ValueError on a bad port
    except ValueError:
        raise HTTPException(422, "url is malformed")
    if parts.scheme not in ("http", "https"):
        raise HTTPException(422, "url must start with http:// or https://")
    if not parts.hostname:
        raise HTTPException(422, "url must include a host")
    if parts.username or parts.password:
        raise HTTPException(422, "urls with embedded credentials are not allowed")
    return url


@app.exception_handler(psycopg.OperationalError)
@app.exception_handler(PoolTimeout)
async def database_unavailable(request, exc):
    return JSONResponse({"detail": "database unavailable"}, status_code=503)


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/readyz")
def readyz():
    try:
        with pool.connection(timeout=2) as conn:
            conn.execute("SELECT 1")
    except (psycopg.Error, PoolTimeout):
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ready"}


@app.post("/api/shorten", status_code=201)
def shorten(body: ShortenRequest):
    url = validate_url(body.url)
    for _ in range(5):
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
        try:
            with pool.connection() as conn:
                conn.execute("INSERT INTO links (code, url) VALUES (%s, %s)", (code, url))
        except psycopg.errors.UniqueViolation:
            continue
        return {"code": code, "path": f"/r/{code}", "url": url}
    raise HTTPException(500, "could not allocate a unique code")


@app.get("/r/{code}")
def follow(code: str):
    if not CODE_RE.fullmatch(code):
        raise HTTPException(404, "unknown code")
    with pool.connection() as conn:
        row = conn.execute(
            "UPDATE links SET clicks = clicks + 1 WHERE code = %s RETURNING url",
            (code,),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "unknown code")
    return RedirectResponse(row[0], status_code=302, headers={"Cache-Control": "no-store"})


@app.get("/api/stats")
def stats():
    with pool.connection() as conn:
        total, clicks = conn.execute(
            "SELECT count(*), coalesce(sum(clicks), 0) FROM links"
        ).fetchone()
        rows = conn.execute(
            "SELECT code, url, clicks, created_at FROM links ORDER BY created_at DESC LIMIT 10"
        ).fetchall()
    return {
        "total_links": total,
        "total_clicks": int(clicks),
        "recent": [
            {"code": c, "url": u, "clicks": k, "created_at": t.isoformat()}
            for c, u, k, t in rows
        ],
    }
