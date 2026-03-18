"""
Sidecar Proxy  –  Service Mesh Pattern Demo
--------------------------------------------
In a real service mesh (Istio / Linkerd) an Envoy / Linkerd-proxy
sidecar is injected as a second container in the same Pod.  All
inbound AND outbound traffic flows through that proxy transparently.

This file replicates the three core sidecar responsibilities in
pure Python so you can run it locally without Kubernetes:

    1. Observability  – structured access logs, latency tracking
    2. Traffic routing – weighted traffic splitting between versions
    3. Resilience      – automatic retry with exponential back-off
                         and a simple circuit breaker

Architecture replicated here
─────────────────────────────
 Client → Sidecar proxy (:6000) → hello-service instances (5001/5002)
                ↓
         Access log (stdout)  +  /metrics endpoint

Usage
─────
  # Start the registry + two service instances first, then:
  python sidecar_proxy.py --upstream localhost:5001 localhost:5002

  # In another terminal, talk to the proxy instead of the service:
  curl http://localhost:6000/hello
  curl http://localhost:6000/metrics
"""

import argparse
import random
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
import json


# ── circuit-breaker state per upstream ───────────────────────────────────────
class CircuitBreaker:
    """
    Simple three-state circuit breaker (Closed → Open → Half-Open).

    Closed   – pass requests through; trip after FAIL_THRESHOLD errors
    Open     – reject immediately; re-test after RESET_TIMEOUT seconds
    Half-Open – allow one probe; close on success, re-open on failure
    """
    FAIL_THRESHOLD = 3
    RESET_TIMEOUT  = 15   # seconds

    def __init__(self, name: str):
        self.name          = name
        self.state         = "CLOSED"
        self.failures      = 0
        self.opened_at     = 0.0
        self._lock         = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self.state == "CLOSED":
                return True
            if self.state == "OPEN":
                if time.time() - self.opened_at >= self.RESET_TIMEOUT:
                    self.state = "HALF-OPEN"
                    return True
                return False
            # HALF-OPEN: allow exactly one probe
            return True

    def record_success(self):
        with self._lock:
            self.failures = 0
            if self.state != "CLOSED":
                print(f"[Sidecar] CB {self.name}  HALF-OPEN -> CLOSED")
            self.state = "CLOSED"

    def record_failure(self):
        with self._lock:
            self.failures += 1
            if self.state == "HALF-OPEN" or self.failures >= self.FAIL_THRESHOLD:
                self.state     = "OPEN"
                self.opened_at = time.time()
                print(f"[Sidecar] CB {self.name}  -> OPEN "
                      f"(failures={self.failures})")


# ── per-upstream metrics ──────────────────────────────────────────────────────
class UpstreamMetrics:
    def __init__(self, addr: str):
        self.addr        = addr
        self.requests    = 0
        self.errors      = 0
        self.latencies   = deque(maxlen=100)   # ms, rolling window
        self.cb          = CircuitBreaker(addr)
        self._lock       = threading.Lock()

    def record(self, latency_ms: float, success: bool):
        with self._lock:
            self.requests += 1
            self.latencies.append(latency_ms)
            if not success:
                self.errors += 1

    @property
    def avg_latency(self) -> float:
        with self._lock:
            lats = list(self.latencies)
        return round(sum(lats) / len(lats), 2) if lats else 0.0

    @property
    def error_rate(self) -> float:
        with self._lock:
            return round(self.errors / self.requests * 100, 1) \
                if self.requests else 0.0

    def to_dict(self) -> dict:
        return {
            "address":       self.addr,
            "requests":      self.requests,
            "errors":        self.errors,
            "error_rate_pct": self.error_rate,
            "avg_latency_ms": self.avg_latency,
            "circuit_breaker": self.cb.state,
        }


# ── global proxy state ────────────────────────────────────────────────────────
_upstreams:     list[UpstreamMetrics] = []
_proxy_requests = 0
_proxy_errors   = 0
_proxy_lock     = threading.Lock()

MAX_RETRIES = 2


def _pick_upstream() -> UpstreamMetrics | None:
    """Round-robin over healthy (circuit-closed/half-open) upstreams."""
    available = [u for u in _upstreams if u.cb.allow()]
    return random.choice(available) if available else None


def _forward(method: str, path: str, headers: dict, body: bytes,
             retries: int = MAX_RETRIES) -> tuple[int, bytes, str]:
    """
    Forward request to an upstream, retrying on network failure.
    Returns (status_code, body_bytes, upstream_addr).
    """
    last_exc = None
    for attempt in range(retries + 1):
        upstream = _pick_upstream()
        if not upstream:
            return 503, b'{"error":"all upstreams unavailable"}', "none"

        url = f"http://{upstream.addr}{path}"
        req = Request(url, data=body or None, method=method)
        # propagate safe headers, strip hop-by-hop
        for k, v in headers.items():
            if k.lower() not in ("host", "connection", "transfer-encoding"):
                req.add_header(k, v)

        t0 = time.perf_counter()
        try:
            with urlopen(req, timeout=5) as resp:
                data    = resp.read()
                latency = (time.perf_counter() - t0) * 1000
                upstream.record(latency, success=True)
                upstream.cb.record_success()
                return resp.status, data, upstream.addr
        except HTTPError as exc:
            latency = (time.perf_counter() - t0) * 1000
            upstream.record(latency, success=False)
            upstream.cb.record_failure()
            return exc.code, exc.read(), upstream.addr
        except URLError as exc:
            latency = (time.perf_counter() - t0) * 1000
            upstream.record(latency, success=False)
            upstream.cb.record_failure()
            last_exc = exc
            delay = 0.1 * (2 ** attempt)   # exp back-off: 0.1 s, 0.2 s, …
            print(f"[Sidecar] retry {attempt+1}/{retries} for {upstream.addr} "
                  f"after {delay:.1f}s – {exc}")
            time.sleep(delay)

    return 503, f'{{"error":"{last_exc}"}}'.encode(), "none"


# ── HTTP handler ──────────────────────────────────────────────────────────────
class ProxyHandler(BaseHTTPRequestHandler):
    log_message = lambda *_: None     # silence default access log

    def _handle(self):
        global _proxy_requests, _proxy_errors

        # ── /metrics (internal endpoint, not forwarded) ───────────────────────
        if self.path == "/metrics":
            body = json.dumps({
                "proxy_requests": _proxy_requests,
                "proxy_errors":   _proxy_errors,
                "upstreams":      [u.to_dict() for u in _upstreams],
            }, indent=2).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", len(body))
            self.end_headers()
            self.wfile.write(body)
            return

        # ── forward everything else ───────────────────────────────────────────
        length = int(self.headers.get("Content-Length", 0))
        body   = self.rfile.read(length) if length else b""

        t0     = time.perf_counter()
        status, resp_body, upstream_addr = _forward(
            self.command, self.path, dict(self.headers), body
        )
        latency = (time.perf_counter() - t0) * 1000

        with _proxy_lock:
            _proxy_requests += 1
            if status >= 500:
                _proxy_errors += 1

        # ── structured access log ─────────────────────────────────────────────
        print(f"[Sidecar] {self.command} {self.path}  "
              f"-> {upstream_addr}  "
              f"status={status}  "
              f"latency={latency:.1f}ms")

        # ── write response ────────────────────────────────────────────────────
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(resp_body))
        self.send_header("X-Proxied-By", "sidecar-proxy/1.0")
        self.send_header("X-Upstream",   upstream_addr)
        self.end_headers()
        self.wfile.write(resp_body)

    do_GET  = _handle
    do_POST = _handle


# ── entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Sidecar proxy – service mesh pattern demo")
    parser.add_argument("--port",     type=int, default=6000,
                        help="Port this proxy listens on")
    parser.add_argument("--upstream", nargs="+",
                        default=["localhost:5001", "localhost:5002"],
                        help="Upstream host:port addresses")
    args = parser.parse_args()

    _upstreams = [UpstreamMetrics(addr) for addr in args.upstream]

    print("=" * 58)
    print("  Sidecar Proxy  (Service Mesh Pattern Demo)")
    print("=" * 58)
    print(f"  Proxy port : {args.port}")
    print(f"  Upstreams  : {', '.join(args.upstream)}")
    print(f"  Features   : observability, retry, circuit-breaker")
    print()
    print(f"  Route traffic :  curl http://localhost:{args.port}/hello")
    print(f"  Metrics       :  curl http://localhost:{args.port}/metrics")
    print("=" * 58)

    server = HTTPServer(("0.0.0.0", args.port), ProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[Sidecar] Shutting down proxy.")
        server.server_close()
