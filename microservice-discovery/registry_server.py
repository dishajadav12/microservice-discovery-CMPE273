"""
Service Registry
----------------
Central registry where microservice instances self-register, send
heartbeats, and deregister on shutdown.  Clients query the registry
to discover healthy instances.

Endpoints
---------
POST /register              – add an instance
POST /heartbeat             – renew an instance's TTL
POST /deregister            – remove an instance
GET  /discover/<service>    – list healthy instances
GET  /services              – admin view of all registered services
GET  /health                – registry health probe
"""

import argparse
import threading
import time
import uuid
from flask import Flask, jsonify, request

app = Flask(__name__)

# ── storage ──────────────────────────────────────────────────────────────────
# { service_name: { instance_id: { host, port, instance_id,
#                                   registered_at, last_heartbeat } } }
_registry: dict = {}
_lock = threading.Lock()

HEARTBEAT_TIMEOUT = 30   # seconds before an instance is considered dead
CLEANUP_INTERVAL  = 10   # how often the reaper thread runs
REGISTRY_PORT     = 5000


# ── background reaper ─────────────────────────────────────────────────────────
def _reaper():
    """Remove instances that have not sent a heartbeat recently."""
    while True:
        time.sleep(CLEANUP_INTERVAL)
        now = time.time()
        with _lock:
            for svc in list(_registry):
                for iid in list(_registry[svc]):
                    age = now - _registry[svc][iid]["last_heartbeat"]
                    if age > HEARTBEAT_TIMEOUT:
                        print(f"[Registry] EXPIRED  {svc}/{iid}  "
                              f"(no heartbeat for {age:.0f}s)")
                        del _registry[svc][iid]
                if not _registry.get(svc):
                    _registry.pop(svc, None)


# ── helpers ───────────────────────────────────────────────────────────────────
def _healthy_instances(service_name: str) -> list:
    now = time.time()
    return [
        inst for inst in _registry.get(service_name, {}).values()
        if now - inst["last_heartbeat"] <= HEARTBEAT_TIMEOUT
    ]


# ── routes ────────────────────────────────────────────────────────────────────
@app.route("/register", methods=["POST"])
def register():
    data = request.get_json(force=True) or {}
    service_name = data.get("service_name", "").strip()
    host         = data.get("host", "localhost").strip()
    port         = data.get("port")
    instance_id  = data.get("instance_id") or str(uuid.uuid4())[:8]

    if not service_name or not port:
        return jsonify({"error": "service_name and port are required"}), 400

    with _lock:
        _registry.setdefault(service_name, {})[instance_id] = {
            "host":            host,
            "port":            int(port),
            "instance_id":     instance_id,
            "registered_at":   time.time(),
            "last_heartbeat":  time.time(),
        }

    print(f"[Registry] REGISTER {service_name}/{instance_id}  {host}:{port}")
    return jsonify({"instance_id": instance_id, "status": "registered"}), 201


@app.route("/heartbeat", methods=["POST"])
def heartbeat():
    data         = request.get_json(force=True) or {}
    service_name = data.get("service_name", "")
    instance_id  = data.get("instance_id", "")

    with _lock:
        inst = _registry.get(service_name, {}).get(instance_id)
        if inst:
            inst["last_heartbeat"] = time.time()
            return jsonify({"status": "ok"}), 200

    return jsonify({"error": "instance not found – re-register"}), 404


@app.route("/deregister", methods=["POST"])
def deregister():
    data         = request.get_json(force=True) or {}
    service_name = data.get("service_name", "")
    instance_id  = data.get("instance_id", "")

    with _lock:
        removed = _registry.get(service_name, {}).pop(instance_id, None)
        if removed and not _registry.get(service_name):
            _registry.pop(service_name, None)

    if removed:
        print(f"[Registry] DEREGISTER {service_name}/{instance_id}")
        return jsonify({"status": "deregistered"}), 200
    return jsonify({"error": "instance not found"}), 404


@app.route("/discover/<service_name>", methods=["GET"])
def discover(service_name):
    instances = _healthy_instances(service_name)
    return jsonify({
        "service_name": service_name,
        "count":        len(instances),
        "instances":    instances,
    }), 200


@app.route("/services", methods=["GET"])
def list_services():
    """Admin endpoint – returns every registered service and instance."""
    with _lock:
        snapshot = {
            svc: list(insts.values())
            for svc, insts in _registry.items()
        }
    return jsonify(snapshot), 200


@app.route("/health", methods=["GET"])
def health():
    with _lock:
        total = sum(len(v) for v in _registry.values())
    return jsonify({"status": "healthy", "registered_instances": total}), 200


# ── entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Service Registry")
    parser.add_argument("--port", type=int, default=5000,
                        help="Port to listen on")
    parser.add_argument("--heartbeat-timeout", type=int, default=30,
                        help="Seconds before an instance is considered dead")
    parser.add_argument("--cleanup-interval", type=int, default=10,
                        help="Seconds between registry cleanup scans")
    args = parser.parse_args()

    HEARTBEAT_TIMEOUT = args.heartbeat_timeout
    CLEANUP_INTERVAL = args.cleanup_interval
    REGISTRY_PORT = args.port

    reaper = threading.Thread(target=_reaper, daemon=True, name="reaper")
    reaper.start()
    print(f"[Registry] Service Registry  ->  http://0.0.0.0:{REGISTRY_PORT}")
    print("[Registry] Heartbeat timeout:", HEARTBEAT_TIMEOUT, "s")
    print("[Registry] Cleanup interval:", CLEANUP_INTERVAL, "s")
    app.run(host="0.0.0.0", port=REGISTRY_PORT, debug=False)
