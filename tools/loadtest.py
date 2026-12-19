#!/usr/bin/env python3
"""Tiny HTTP load generator (standard library only).
Example: python tools/loadtest.py http://192.168.150.200/r/CODE -c 8 -d 30
"""
import argparse
import http.client
import threading
import time
from urllib.parse import urlsplit


def worker(parts, method, body, stop, lat, codes, lock):
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    headers = {"Content-Type": "application/json"} if body else {}
    conn = None
    while not stop.is_set():
        t0 = time.perf_counter()
        try:
            if conn is None:
                conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=10)
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            resp.read()
            code = resp.status
        except Exception:
            code = 0
            if conn is not None:
                conn.close()
            conn = None
        dt = time.perf_counter() - t0
        with lock:
            lat.append(dt)
            codes[code] = codes.get(code, 0) + 1


def pct(sorted_vals, p):
    return sorted_vals[min(len(sorted_vals) - 1, int(len(sorted_vals) * p))] * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--method", default="GET")
    ap.add_argument("--body", default=None)
    ap.add_argument("-c", "--concurrency", type=int, default=4)
    ap.add_argument("-d", "--duration", type=float, default=20)
    a = ap.parse_args()
    parts = urlsplit(a.url)
    stop, lock = threading.Event(), threading.Lock()
    lat, codes = [], {}
    threads = [
        threading.Thread(target=worker, args=(parts, a.method, a.body, stop, lat, codes, lock), daemon=True)
        for _ in range(a.concurrency)
    ]
    t0 = time.time()
    for t in threads:
        t.start()
    try:
        time.sleep(a.duration)
    except KeyboardInterrupt:
        pass
    stop.set()
    for t in threads:
        t.join(timeout=12)
    elapsed = time.time() - t0
    lat.sort()
    print(f"requests={len(lat)} elapsed={elapsed:.1f}s rate={len(lat) / elapsed:.1f}/s codes={codes}")
    if lat:
        print(f"latency ms: p50={pct(lat, .5):.0f} p95={pct(lat, .95):.0f} p99={pct(lat, .99):.0f}")


main()
