# HellWire

Send files between devices on the same Wi-Fi. No internet, no cloud.

Building this to learn how LAN discovery and file transfers actually work under the hood (inspired by LocalSend / AirDrop).

## What works right now
- **Discovery:** Uses mDNS (`_hellwire._tcp.local`) so devices find each other automatically without typing IPs.
- **Peer list (`GET /peers`):** Shows active devices on the network. Drops peers that go quiet for 25s.
- **Uploads (`POST /upload`):** Streams files in chunks (1 GB limit), validates filenames, avoids overwriting (`photo (1).png`), and only moves the file into place once the upload finishes.

## Next up
- **Accept/reject handshake:** Sender asks first, receiver approves or denies, then bytes move.

## Stack
Python, FastAPI, `zeroconf` (async)

## Run it
```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install fastapi uvicorn zeroconf
uvicorn app.main:app --host 0.0.0.0 --reload --port 8000
```

## For testing across devices on the same Wifi:
1. On the receiver, run
    ```bash
    ipconfig getifaddr en0
    ```
    to grab its local IP.
3. On the sender, open http://(receiver-ip):8000/test-upload.
