# Microservice Discovery in Python 3

A self-contained implementation of **service registration & discovery**,
demonstrating two service instances, a central registry, and a client
that randomly load-balances across discovered instances.

An optional **Service Mesh Sidecar Proxy** (the `sidecar_proxy.py` module)
shows the same traffic-routing, observability, and resilience concepts that
Istio / Linkerd provide at the infrastructure level.

---

## Architecture

### Core (Service Registry Pattern)

```
  ┌─────────────────────────────────────────────────────────────┐
  │                    Service Registry  :5000                  │
  │  POST /register    POST /heartbeat   POST /deregister       │
  │  GET  /discover/<name>               GET  /services         │
  └────────┬──────────────────┬──────────────────┬─────────────┘
           │ register          │ register          │ discover
           ▼                   ▼                   ▼
  ┌────────────────┐  ┌────────────────┐  ┌────────────────────┐
  │ hello-service  │  │ hello-service  │  │  Discovery Client  │
  │  instance #1   │  │  instance #2   │  │                    │
  │    :5001       │  │    :5002       │  │  1. get instances  │
  │                │  │                │  │  2. pick random    │
  │  GET /hello    │◄─┼────────────────┼──│  3. call service   │
  │  GET /health   │  │  GET /hello    │  └────────────────────┘
  └────────────────┘  └────────────────┘
```

### Optional – Service Mesh Sidecar Pattern

```
  ┌──────────┐    ┌──────────────────────────────────┐
  │  Client  │───►│  Sidecar Proxy  :6000            │
  └──────────┘    │                                  │
                  │  • Observability (access log)     │
                  │  • Retry + exponential back-off   │
                  │  • Circuit Breaker (per upstream) │
                  │  • /metrics endpoint              │
                  └──────────┬───────────┬────────────┘
                             │           │
                             ▼           ▼
                       :5001            :5002
                  (hello-service   (hello-service
                   instance #1)    instance #2)
```

In **real** service meshes (Istio / Linkerd):

| Concept           | This demo              | Istio / Linkerd               |
|-------------------|------------------------|-------------------------------|
| Sidecar process   | `sidecar_proxy.py`     | Envoy / linkerd-proxy         |
| Injection         | manual                 | automatic (mutating webhook)  |
| Traffic routing   | random pick            | VirtualService / TrafficSplit |
| Observability     | stdout access log      | Prometheus + Grafana / Jaeger |
| Security          | none                   | mTLS between all sidecars     |
| Service discovery | registry_server.py     | Kubernetes Service + DNS      |

---

## Files

| File                 | Role                                              |
|----------------------|---------------------------------------------------|
| `registry_server.py` | Service Registry (Flask, port 5000)               |
| `hello_service.py`   | Microservice instance (Flask, configurable port)  |
| `discovery_client.py`| Client: discovers instances, calls random one     |
| `sidecar_proxy.py`   | Optional sidecar proxy (circuit-breaker + metrics)|
| `requirements.txt`   | Python dependencies                               |
| `start.ps1`          | Windows PowerShell launcher                       |

---

## Quick Start

### 1 – Install dependencies

```powershell
cd e:\MSSE\273\microservice-discovery
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 2 – One-command launch (PowerShell)

```powershell
# Opens the registry + 2 service windows, then runs the client
.\start.ps1

# Enable sidecar proxy as well
.\start.ps1 -Mesh
```

The launcher uses demo-friendly settings so service removal is visible quickly:
- registry heartbeat timeout: 12 s
- registry cleanup interval: 2 s
- service heartbeat interval: 3 s

### 3 – Manual launch (four terminals)

**Terminal 1 – Registry**
```powershell
.\.venv\Scripts\python.exe registry_server.py --heartbeat-timeout 12 --cleanup-interval 2
```

**Terminal 2 – Service instance #1**
```powershell
.\.venv\Scripts\python.exe hello_service.py --port 5001 --heartbeat-interval 3
```

**Terminal 3 – Service instance #2**
```powershell
.\.venv\Scripts\python.exe hello_service.py --port 5002 --heartbeat-interval 3
```

**Terminal 4 – Client**
```powershell
.\.venv\Scripts\python.exe discovery_client.py
```

---

## Service Mesh Demo

```powershell
# Terminal 5 – after starting the two service instances
.\.venv\Scripts\python.exe sidecar_proxy.py --upstream localhost:5001 localhost:5002

# Route traffic through the proxy (any terminal)
curl http://localhost:6000/hello

# Check per-upstream metrics & circuit-breaker state
curl http://localhost:6000/metrics
```

To trigger the **circuit breaker**, stop one service instance and watch the proxy
open the breaker, retry on the other upstream, then close again after the
reset timeout.

For the service discovery demo, if you close a service window instead of pressing Ctrl+C,
the registry removes it after the heartbeat timeout expires. With the launcher defaults,
that is usually visible within about 12 to 14 seconds.

---

## Key Concepts Demonstrated

| Concept                   | Where                                     |
|---------------------------|-------------------------------------------|
| Self-registration         | `hello_service.py` → `POST /register`     |
| Heartbeat / TTL           | 10 s heartbeat, 30 s expiry in registry   |
| Graceful deregistration   | SIGINT/SIGTERM handler calls `/deregister`|
| Client-side load-balancing| `discovery_client.py` – `random.choice`   |
| Re-discovery per request  | client re-queries registry each call      |
| Sidecar observability     | `sidecar_proxy.py` – structured logs      |
| Retry + back-off          | `sidecar_proxy.py` – `_forward()`         |
| Circuit breaker           | `sidecar_proxy.py` – `CircuitBreaker`     |

---

## Registry API Reference

| Method | Path                      | Body / Params                       | Description                |
|--------|---------------------------|-------------------------------------|----------------------------|
| POST   | `/register`               | `{service_name, host, port}`        | Register an instance       |
| POST   | `/heartbeat`              | `{service_name, instance_id}`       | Renew TTL                  |
| POST   | `/deregister`             | `{service_name, instance_id}`       | Remove an instance         |
| GET    | `/discover/<service_name>`| –                                   | List healthy instances     |
| GET    | `/services`               | –                                   | Admin: all registered data |
| GET    | `/health`                 | –                                   | Registry health probe      |
