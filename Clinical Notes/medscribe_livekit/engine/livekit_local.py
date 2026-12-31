"""A local LiveKit server for Phase 0: bound to 127.0.0.1 only, keys passed in memory, nothing written to disk.

* The configuration (ports, the 127.0.0.1 binding, the key pair) is passed through the LIVEKIT_CONFIG environment variable of the child
  process only: no config file, no secret on the command line (which other local users could read from the process list).
* ``room.auto_create`` is off: a token can only join a room that MedMind's side created (RoomControl.create_room).
* No recording, egress, ingress, webhook, TURN or Redis is configured; media flows over 127.0.0.1 only (node_ip, no external IP lookup).
* Media over TCP is OFF: in livekit-server 1.13.11 the RTC TCP port always listens on every interface (mediatransportutil
  rtcconfig/webrtc_config.go: net.ListenTCP with no address), and ``bind_addresses`` covers only the signalling port. Media therefore uses
  the UDP port alone, restricted to the loopback address (``enable_loopback_candidate`` + ``ips.includes: 127.0.0.1/32``); the M3 tests
  check every socket the server process listens on.
* No public STUN: when ``rtc.stun_servers`` is empty, livekit-server 1.13.11 hands every client Google's and Twilio's STUN servers
  (pkg/service/roommanager.go, rtcconfig.DefaultStunServers). Here it names a local "STUN sink" instead: a UDP socket this launcher holds
  on 127.0.0.1 for the server's whole life. It receives the clients' STUN binding requests and never answers, so no request leaves the
  machine and no public name is ever looked up. (Pointing STUN at the server's own media port instead was tried and broke media.)
* The server's log is kept in a bounded in-memory buffer for the tests to inspect, never written to a file.
"""

from __future__ import annotations

import collections
import ipaddress
import os
import socket
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Deque, List, Optional

LOOPBACK = "127.0.0.1"
ENV_SERVER_EXE = "MEDMIND_LIVEKIT_SERVER_EXE"


class ServerError(RuntimeError):
    pass


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((LOOPBACK, 0))
        return s.getsockname()[1]


def require_loopback(url: str) -> str:
    """Refuse any URL that does not point at this machine's loopback interface."""
    host = urllib.parse.urlparse(url).hostname or ""
    try:
        ok = ipaddress.ip_address(host).is_loopback
    except ValueError:
        ok = False
    if not ok:
        raise ServerError("only a loopback LiveKit URL is allowed in Phase 0")
    return url


class LocalLiveKitServer:
    def __init__(self, exe: Path, api_key: str, api_secret: str, port: Optional[int] = None, udp_port: Optional[int] = None,
                 log_level: str = "info") -> None:
        if not api_key or not api_secret or len(api_secret) < 32:
            raise ServerError("a key and a secret of at least 32 characters are required")
        self.exe = Path(exe)
        self._key, self._secret = api_key, api_secret
        self.port = port or free_port()
        self.udp_port = udp_port or free_port()
        self._level = log_level
        self._proc: Optional[subprocess.Popen] = None
        self._log: Deque[str] = collections.deque(maxlen=20_000)
        self._reader: Optional[threading.Thread] = None
        self._stun_sink: Optional[socket.socket] = None

    @property
    def ws_url(self) -> str:
        return f"ws://{LOOPBACK}:{self.port}"

    @property
    def http_url(self) -> str:
        return f"http://{LOOPBACK}:{self.port}"

    def _config(self) -> str:
        return (
            f"port: {self.port}\n"
            f"bind_addresses: [\"{LOOPBACK}\"]\n"
            "rtc:\n"
            "  tcp_port: 0\n"
            f"  udp_port: {self.udp_port}\n"
            "  use_external_ip: false\n"
            f"  node_ip: {LOOPBACK}\n"
            "  enable_loopback_candidate: true\n"
            f"  stun_servers: [\"{LOOPBACK}:{self.stun_sink_port}\"]\n"
            "  ips:\n"
            f"    includes: [\"{LOOPBACK}/32\"]\n"
            "room:\n"
            "  auto_create: false\n"
            "  empty_timeout: 60\n"
            f"logging:\n  level: {self._level}\n"
            f"keys:\n  {self._key}: {self._secret}\n"
        )

    @property
    def stun_sink_port(self) -> int:
        if self._stun_sink is None:
            self._stun_sink = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._stun_sink.bind((LOOPBACK, 0))
            self._stun_sink.setblocking(False)
        return self._stun_sink.getsockname()[1]

    def stun_requests_seen(self) -> int:
        """Drain the sink; count STUN messages (magic cookie 0x2112A442 at bytes 4-8). Their payload is discarded."""
        n = 0
        if self._stun_sink is None:
            return 0
        while True:
            try:
                data = self._stun_sink.recv(2048)
            except (BlockingIOError, OSError):
                return n
            if len(data) >= 20 and data[4:8] == b"\x21\x12\xa4\x42":
                n += 1

    def start(self, timeout_s: float = 30.0) -> "LocalLiveKitServer":
        if not self.exe.is_file():
            raise ServerError(f"{ENV_SERVER_EXE} does not point at livekit-server")
        env = {k: v for k, v in os.environ.items() if not k.startswith("LIVEKIT_")}
        env["LIVEKIT_CONFIG"] = self._config()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen([str(self.exe)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      creationflags=flags)
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise ServerError("livekit-server exited during start-up")
            try:
                with socket.create_connection((LOOPBACK, self.port), timeout=0.5) as s:
                    s.sendall(b"GET / HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n")
                    if b"200" in s.recv(64):
                        return self
            except OSError:
                pass
            time.sleep(0.2)
        self.stop()
        raise ServerError("livekit-server did not become ready")

    def _read(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for raw in self._proc.stdout:
            self._log.append(raw.decode("utf-8", errors="replace").rstrip())

    def log_lines(self) -> List[str]:
        return list(self._log)

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        if self._stun_sink is not None and self._proc is None:
            self._stun_sink.close()
            self._stun_sink = None
        if self._proc is None:
            return
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(10)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait(10)
        self._proc = None
        if self._stun_sink is not None:
            self._stun_sink.close()
            self._stun_sink = None

    def __enter__(self) -> "LocalLiveKitServer":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
