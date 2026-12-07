import asyncio
import logging
import socket
import time
import uuid
from dataclasses import dataclass
from zeroconf import IPVersion, ServiceInfo, ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf

logger = logging.getLogger(__name__)

SERVICE_TYPE = "_hellwire._tcp.local."
PEER_TTL_SECONDS = 25.0
HEARTBEAT_INTERVAL_SECONDS = 5.0
RESOLVE_TIMEOUT_MS = 1500


def get_local_ip() -> str | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        if ip.startswith("127."):
            return None
        return ip
    except OSError:
        return None
    finally:
        s.close()


@dataclass
class Peer:
    instance_name: str
    alias: str
    device_model: str
    version: str
    ip: str
    port: int
    last_seen_monotonic: float

    def to_dict(self) -> dict:
        return {
            "instance_name": self.instance_name,
            "alias": self.alias,
            "device_model": self.device_model,
            "version": self.version,
            "ip": self.ip,
            "port": self.port,
        }


class PeerRegistry:
    """In-memory store of active LAN peers (framework-agnostic)."""

    def __init__(self, ttl_seconds: float = PEER_TTL_SECONDS):
        self._peers: dict[str, Peer] = {}
        self.ttl_seconds = ttl_seconds

    def upsert(self, peer: Peer) -> None:
        self._peers[peer.instance_name] = peer

    def touch(self, instance_name: str) -> None:
        peer = self._peers.get(instance_name)
        if peer:
            peer.last_seen_monotonic = time.monotonic()

    def remove(self, instance_name: str) -> Peer | None:
        return self._peers.pop(instance_name, None)

    def prune_stale(self, ttl_seconds: float | None = None) -> list[Peer]:
        limit = self.ttl_seconds if ttl_seconds is None else ttl_seconds
        now = time.monotonic()
        stale_names = [
            name
            for name, peer in self._peers.items()
            if (now - peer.last_seen_monotonic) > limit
        ]
        removed: list[Peer] = []
        for name in stale_names:
            peer = self._peers.pop(name, None)
            if peer:
                removed.append(peer)
        return removed

    def list_peers(self, ttl_seconds: float | None = None) -> list[dict]:
        self.prune_stale(ttl_seconds=ttl_seconds)
        return [peer.to_dict() for peer in self._peers.values()]


class HellWireAdvertiser:
    def __init__(self, port: int = 8000, alias: str | None = None):
        self.port = port
        raw_alias = alias or socket.gethostname()
        safe_label = "".join(ch if ch.isalnum() or ch == "-" else "-" for ch in raw_alias).strip("-") or "peer"
        short_id = uuid.uuid4().hex[:8]
        self.alias = raw_alias
        self.instance_name = f"{safe_label}-{short_id}.{SERVICE_TYPE}"
        self.aiozc: AsyncZeroconf | None = None
        self.service_info: ServiceInfo | None = None
        self._registered = False

    async def start(self, aiozc: AsyncZeroconf) -> None:
        if self._registered:
            return

        local_ip = get_local_ip()
        if not local_ip:
            logger.warning("[mDNS] No non-loopback LAN IP detected; skipping service advertisement")
            return

        ip_bytes = socket.inet_aton(local_ip)
        properties = {
            "version": "1.0.0",
            "alias": self.alias,
            "device_model": "Python Backend",
        }

        self.service_info = ServiceInfo(
            type_=SERVICE_TYPE,
            name=self.instance_name,
            addresses=[ip_bytes],
            port=self.port,
            properties=properties,
        )

        self.aiozc = aiozc
        await self.aiozc.async_register_service(self.service_info, allow_name_change=True)
        self.instance_name = self.service_info.name
        self._registered = True
        logger.info("[mDNS] Registered %s on %s:%s", self.instance_name, local_ip, self.port)

    async def stop(self) -> None:
        if not self._registered:
            return

        if self.aiozc and self.service_info:
            logger.info("[mDNS] Unregistering %s", self.service_info.name)
            await self.aiozc.async_unregister_service(self.service_info)

        self.service_info = None
        self.aiozc = None
        self._registered = False


class HellWireBrowser:
    """Listens for _hellwire._tcp.local. peers using AsyncServiceBrowser."""

    def __init__(
        self,
        registry: PeerRegistry,
        ignore_instance_name: str | None = None,
        ttl_seconds: float = PEER_TTL_SECONDS,
        heartbeat_interval: float = HEARTBEAT_INTERVAL_SECONDS,
    ):
        self.registry = registry
        self.ignore_instance_name = ignore_instance_name
        self.ttl_seconds = ttl_seconds
        self.heartbeat_interval = heartbeat_interval
        self.aiozc: AsyncZeroconf | None = None
        self.browser: AsyncServiceBrowser | None = None
        self._tasks: set[asyncio.Task] = set()
        self._pending: dict[str, asyncio.Task] = {}
        self._started = False

    def _track(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._on_task_done)
        return task

    def _on_task_done(self, task: asyncio.Task) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.error("[mDNS] Background task failed: %s", exc)

    def _on_state_change(
        self,
        zeroconf,
        service_type: str,
        name: str,
        state_change: ServiceStateChange,
    ) -> None:
        if not self._started:
            return
        if self.ignore_instance_name and name == self.ignore_instance_name:
            return

        old = self._pending.pop(name, None)
        if old and not old.done():
            old.cancel()

        if state_change is ServiceStateChange.Removed:
            removed = self.registry.remove(name)
            if removed:
                logger.info("[mDNS] Peer left: %s (%s:%s)", removed.alias, removed.ip, removed.port)
            return

        if state_change in (ServiceStateChange.Added, ServiceStateChange.Updated):
            self._pending[name] = self._track(self._resolve_and_store(service_type, name))

    async def _resolve_and_store(self, service_type: str, name: str) -> None:
        try:
            if not self.aiozc:
                return

            info = await self.aiozc.async_get_service_info(
                service_type,
                name,
                timeout=RESOLVE_TIMEOUT_MS,
            )
            if info is None:
                return

            ipv4_addrs = info.parsed_addresses(IPVersion.V4Only)
            if not ipv4_addrs or info.port is None:
                return

            props = info.decoded_properties
            alias = props.get("alias") or name.split(".")[0]
            peer = Peer(
                instance_name=name,
                alias=alias,
                device_model=props.get("device_model", "Unknown"),
                version=props.get("version", "unknown"),
                ip=ipv4_addrs[0],
                port=info.port,
                last_seen_monotonic=time.monotonic(),
            )
            self.registry.upsert(peer)
            logger.info("[mDNS] Peer active: %s (%s:%s)", peer.alias, peer.ip, peer.port)
        except asyncio.CancelledError:
            raise
        finally:
            if self._pending.get(name) is asyncio.current_task():
                self._pending.pop(name, None)

    async def _prune_loop(self) -> None:
        try:
            while self._started:
                await asyncio.sleep(self.heartbeat_interval)
                removed_peers = self.registry.prune_stale(self.ttl_seconds)
                for peer in removed_peers:
                    logger.info("[mDNS] Peer expired: %s (%s:%s)", peer.alias, peer.ip, peer.port)
        except asyncio.CancelledError:
            raise

    async def start(self, aiozc: AsyncZeroconf) -> None:
        if self._started:
            return

        self.aiozc = aiozc
        self._started = True
        self.browser = AsyncServiceBrowser(
            self.aiozc.zeroconf,
            SERVICE_TYPE,
            handlers=[self._on_state_change],
        )
        self._track(self._prune_loop())
        logger.info("[mDNS] Browsing for %s", SERVICE_TYPE)

    async def stop(self) -> None:
        if not self._started:
            return

        self._started = False
        if self.browser:
            await self.browser.async_cancel()
            self.browser = None

        self._pending.clear()
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        self.aiozc = None
