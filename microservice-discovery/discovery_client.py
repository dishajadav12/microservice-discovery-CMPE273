"""
Discovery Client
----------------
Queries the Service Registry to find all healthy instances of
'hello-service', picks one at random (client-side load-balancing),
calls it, and prints the result.

Repeats NUM_CALLS times so you can watch the random distribution
across the two running instances.

Usage:
    python discovery_client.py [--registry URL] [--service NAME] [--calls N]
"""

import argparse
import random
import sys
import time

import requests

# ── defaults ──────────────────────────────────────────────────────────────────
REGISTRY_URL = "http://localhost:5000"
SERVICE_NAME = "hello-service"
NUM_CALLS    = 8
CALL_DELAY   = 0.8   # seconds between calls


# ── discovery ─────────────────────────────────────────────────────────────────
def discover(service_name: str) -> list:
    """Return a list of healthy instance dicts from the registry."""
    url = f"{REGISTRY_URL}/discover/{service_name}"
    try:
        r = requests.get(url, timeout=5)
        r.raise_for_status()
        return r.json().get("instances", [])
    except requests.RequestException as exc:
        print(f"[Client] Cannot reach registry at {REGISTRY_URL}: {exc}")
        return []


# ── call ──────────────────────────────────────────────────────────────────────
def call_instance(instance: dict) -> dict | None:
    """Send a GET /hello to the chosen instance."""
    url = f"http://{instance['host']}:{instance['port']}/hello"
    try:
        r = requests.get(url, timeout=5)
        r.raise_for_status()
        return r.json()
    except requests.RequestException as exc:
        print(f"[Client] Call to {url} failed: {exc}")
        return None


# ── main ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Service Discovery Client")
    parser.add_argument("--registry", default=REGISTRY_URL,
                        help="Registry base URL")
    parser.add_argument("--service",  default=SERVICE_NAME,
                        help="Service name to discover")
    parser.add_argument("--calls",    type=int, default=NUM_CALLS,
                        help="Number of service calls to make")
    args = parser.parse_args()

    print("=" * 58)
    print("  Service Discovery Client")
    print(f"  Registry : {args.registry}")
    print(f"  Service  : {args.service}")
    print(f"  Calls    : {args.calls}")
    print("=" * 58)
    print()

    # ── initial discovery ─────────────────────────────────────────────────────
    instances = discover(args.service)
    if not instances:
        print(f"[Client] No instances of '{args.service}' found in registry.")
        print("[Client] Make sure the registry and at least one service "
              "instance are running.")
        sys.exit(1)

    print(f"[Client] Discovered {len(instances)} instance(s):")
    for inst in instances:
        print(f"         • {inst['host']}:{inst['port']}  "
              f"(ID={inst['instance_id']})")
    print()

    # ── call loop ─────────────────────────────────────────────────────────────
    hit_counts: dict[str, int] = {}

    for i in range(1, args.calls + 1):
        print(f"── Request {i}/{args.calls} " + "─" * 38)

        # Re-discover on every call so new / deregistered instances are
        # reflected immediately (in a real app you'd cache with a short TTL).
        instances = discover(args.service)
        if not instances:
            print("[Client] No healthy instances available – skipping.")
            time.sleep(CALL_DELAY)
            continue

        print(f"[Client] Registry now shows {len(instances)} healthy instance(s)")

        # ── random instance selection (client-side load-balancing) ────────────
        chosen = random.choice(instances)
        iid    = chosen["instance_id"]
        print(f"[Client] -> Chosen  : {chosen['host']}:{chosen['port']}  "
               f"(ID={iid})")

        result = call_instance(chosen)
        if result:
            print(f"[Client] <- Response: {result['message']}  "
                f"[port={result['port']}]")
            hit_counts[iid] = hit_counts.get(iid, 0) + 1
        else:
            print("[Client] <- (no response)")

        time.sleep(CALL_DELAY)

    # ── summary ───────────────────────────────────────────────────────────────
    print()
    print("=" * 58)
    print("  Load-balancing summary")
    print("=" * 58)
    total = sum(hit_counts.values())
    for iid, count in sorted(hit_counts.items(),
                              key=lambda x: x[1], reverse=True):
        pct = count / total * 100 if total else 0
        bar = "#" * count
        print(f"  {iid}  {bar}  {count}/{total} ({pct:.0f}%)")
    print()


if __name__ == "__main__":
    main()
