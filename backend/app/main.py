from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from zeroconf import IPVersion
from zeroconf.asyncio import AsyncZeroconf

from app.routes.peers import router as peers_router
from app.routes.transfer import router as trasnfer_router
from app.services.discovery_service import (
    HellWireAdvertiser,
    HellWireBrowser,
    PeerRegistry,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    zc = AsyncZeroconf(ip_version=IPVersion.V4Only)
    registry = PeerRegistry()
    advertiser = HellWireAdvertiser(port=8000)
    await advertiser.start(zc)

    browser = HellWireBrowser(
        registry=registry,
        ignore_instance_name=advertiser.instance_name,
    )
    await browser.start(zc)

    app.state.peer_registry = registry
    try:
        yield
    finally:
        await browser.stop()
        await advertiser.stop()
        await zc.async_close()



app = FastAPI(lifespan=lifespan)

app.include_router(trasnfer_router)
app.include_router(peers_router)


@app.get("/")
def home():
    return {"message": "HellWire is running. Lets goooooo"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/test-upload", response_class=HTMLResponse)
async def test_upload():
    html_path = Path(__file__).resolve().parents[1] / "upload_test.html"
    return html_path.read_text()