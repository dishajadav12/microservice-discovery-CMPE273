"""
Hello Microservice
------------------
A simple service that registers itself with the registry on startup,
sends periodic heartbeats, and deregisters cleanly on shutdown.

Run two instances on different ports to demonstrate multi-instance
service discovery:

    python hello_service.py --port 5001
    python hello_service.py --port 5002

Options
-------
--port       Listening port           (default: 5001)
--host       Advertised host          (default: localhost)
--registry   Registry base URL        (default: http://localhost:5000)
--name       Service name to register (default: hello-service)
"""

import argparse
import signal
import sys
import threading
import time
import uuid

import requests
from flask import Flask, jsonify

# ── runtime config (filled in main) ──────────────────────────────────────────
SERVICE_NAME  = "hello-service"
SERVICE_HOST  = "localhost"
SERVICE_PORT  = 5001
REGISTRY_URL  = "http://localhost:5000"
INSTANCE_ID   = str(uuid.uuid4())[:8]

HEARTBEAT_INTERVAL = 10   # seconds between heartbeats

app = Flask(__name__)

# ── registry helpers ──────────────────────────────────────────────────────────
def _register():
    payload = {
        "service_name": SERVICE_NAME,
        "host":         SERVICE_HOST,
        "port":         SERVICE_PORT,
        "instance_id":  INSTANCE_ID,
    }
    for attempt in range(1, 6):
        try:
            r = requests.post(f"{REGISTRY_URL}/register",
                              json=payload, timeout=5)
            if r.status_code == 201:
                print(f"[{SERVICE_NAME}:{SERVICE_PORT}] Registered "
                      f"(ID={INSTANCE_ID})")
                return
            print(f"[{SERVICE_NAME}:{SERVICE_PORT}] Registration "
                  f"failed ({r.status_code}): {r.text}")
        except requests.RequestException as exc:
            print(f"[{SERVICE_NAME}:{SERVICE_PORT}] Registry unreachable "
                  f"(attempt {attempt}): {exc}")
            time.sleep(2)
    print(f"[{SERVICE_NAME}:{SERVICE_PORT}] Could not register – aborting.")
    sys.exit(1)


def _heartbeat_loop():
    while True:
        time.sleep(HEARTBEAT_INTERVAL)
        try:
            requests.post(
                f"{REGISTRY_URL}/heartbeat",
                json={"service_name": SERVICE_NAME, "instance_id": INSTANCE_ID},
                timeout=5,
            )
        except requests.RequestException:
            pass   # registry may be briefly unavailable


def _deregister():
    try:
        requests.post(
            f"{REGISTRY_URL}/deregister",
            json={"service_name": SERVICE_NAME, "instance_id": INSTANCE_ID},
            timeout=5,
        )
        print(f"[{SERVICE_NAME}:{SERVICE_PORT}] Deregistered.")
    except requests.RequestException:
        pass


# ── routes ────────────────────────────────────────────────────────────────────
@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status":      "healthy",
        "service":     SERVICE_NAME,
        "instance_id": INSTANCE_ID,
        "host":        SERVICE_HOST,
        "port":        SERVICE_PORT,
    }), 200


@app.route("/hello", methods=["GET"])
def hello():
    return jsonify({
        "message":     f"Hello from {SERVICE_NAME}!",
        "instance_id": INSTANCE_ID,
        "host":        SERVICE_HOST,
        "port":        SERVICE_PORT,
        "timestamp":   time.time(),
    }), 200


@app.route("/info", methods=["GET"])
def info():
    return jsonify({
        "service":      SERVICE_NAME,
        "instance_id":  INSTANCE_ID,
        "host":         SERVICE_HOST,
        "port":         SERVICE_PORT,
        "registry_url": REGISTRY_URL,
        "uptime_s":     round(time.time() - _start_time, 2),
    }), 200


# ── signal handling ───────────────────────────────────────────────────────────
def _shutdown(sig, frame):
    print(f"\n[{SERVICE_NAME}:{SERVICE_PORT}] Shutting down …")
    _deregister()
    sys.exit(0)


# ── entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Hello Microservice")
    parser.add_argument("--port",     type=int, default=5001,
                        help="Port to listen on")
    parser.add_argument("--host",     default="localhost",
                        help="Advertised host name")
    parser.add_argument("--registry", default="http://localhost:5000",
                        help="Registry base URL")
    parser.add_argument("--name",     default="hello-service",
                        help="Service name used for registration")
    parser.add_argument("--heartbeat-interval", type=int, default=10,
                        help="Seconds between registry heartbeats")
    args = parser.parse_args()

    SERVICE_NAME = args.name
    SERVICE_HOST = args.host
    SERVICE_PORT = args.port
    REGISTRY_URL = args.registry
    HEARTBEAT_INTERVAL = args.heartbeat_interval

    _start_time = time.time()

    signal.signal(signal.SIGINT,  _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    _register()

    hb = threading.Thread(target=_heartbeat_loop, daemon=True, name="heartbeat")
    hb.start()

    print(f"[{SERVICE_NAME}] Instance {INSTANCE_ID}  ->  "
           f"http://{SERVICE_HOST}:{SERVICE_PORT}")
    print(f"[{SERVICE_NAME}:{SERVICE_PORT}] Heartbeat interval: "
          f"{HEARTBEAT_INTERVAL}s")
    app.run(host="0.0.0.0", port=SERVICE_PORT, debug=False)
