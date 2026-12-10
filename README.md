# HellWire

Send a file from one laptop to another on the same Wi-Fi. No internet. No cloud server in between.

Like LocalSend / AirDrop, but built by me to learn how networks actually talk to each other.

## What it does today

- **Discovery** — every running app announces itself with mDNS (service `_hellwire._tcp.local`). Other devices find it on their own, no IP addresses to type anywhere.
- **Peer list** — `GET /peers` returns the devices found so far. Peers that go quiet for 25 seconds drop off the list.
- **File upload** — `POST /upload` receives the file in chunks, checks the filename and a 1 GB size limit while writing, and only shows the finished file once the whole transfer is done. Existing filenames are never overwritten (`photo (1).png`, `(2)`, ...).

## What is being built next

- **Consent before sending** — a two-phase handshake: the sender asks first, the receiver accepts or rejects, and only then do file bytes move. The session layer (create → wait → expire after 60s) exists in `backend/app/services/session_service.py`; the HTTP endpoint that uses it is the next step.

## Tech

- Python + FastAPI — HTTP server
- Python zeroconf (async) — mDNS discovery
- Just files on disk for storage (no database)

## Run it

```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install fastapi uvicorn zeroconf
uvicorn app.main:app --reload --port 8000
```

Then open `http://localhost:8000/test-upload` to try an upload, or `GET /peers` to see who is around. Run a second copy on another machine on the same Wi-Fi and they will see each other.

## Honest limits

- Same network only. mDNS is multicast, so discovery does not work across different subnets or on Wi-Fi with client isolation (common in hostels).
- Plain HTTP on the LAN for now — no login, no encryption yet. That is the roadmap, not a secret.
- Memory only. The peer list and sessions live in RAM, so a restart starts clean.
- A peer's name is just a claim anyone can make. Finding a device is not the same as trusting it.

## Structure

```
backend/
  app/
    main.py                    # starts discovery on boot, mounts routes
    routes/peers.py            # GET /peers
    routes/transfer.py         # POST /upload
    services/discovery_service.py   # mDNS announce + browse, peer registry
    services/transfer_service.py    # chunked streaming, temp file, safe save
    services/session_service.py     # two-phase handshake sessions (in progress)
  upload_test.html             # manual test page
```
