"""One-time preparation of the Docker deployment. Run it with the Backend's own Python, on the computer that runs SQL Server:

    python docker/setup.py                        checks everything, then writes docker/.env and docker/generated
    python docker/setup.py --ip 192.168.1.20      when the Wi-Fi address it finds is not the right one
    python docker/setup.py --cert medmind.pem --key medmind-key.pem  the HTTPS certificate you already use (mkcert's file for the site, never its root)
    python docker/setup.py --host medmind.home    when the certificate is for a name that leads to this computer, not for its address

Run it again when the Wi-Fi address or a setting in Backend/.env changes, then:  docker compose up -d --build
It reads Backend/.env and never changes it (one exception: it adds STATE_ENCRYPTION_KEY when that is missing, and says so). It connects to SQL Server
only to ask "SELECT 1" and changes nothing there. It prints names of settings, never values."""
from __future__ import annotations

import argparse
import base64
import datetime
import importlib.metadata as metadata
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
OUT = HERE / "generated"
LOCAL = re.compile(r"(?<![\w.])(?:127\.0\.0\.1|localhost)(?![\w.])", re.I)
FLAGS = ("CLINICAL_NOTES_ENABLED", "CONSULTATION_SESSIONS_ENABLED", "CONSULTATION_ROOM_ENABLED", "CONSULTATION_AGENT_ENABLED", "CLINICAL_NOTES_WORKFLOW_ENABLED",
         "CLINICAL_NOTES_APPROVAL_ENABLED")
REQUIRED = ("APP_ENV", "DB_NAME", "DB_SERVER", "DB_USER", "DB_PASSWORD", "CLINICAL_AGENT_DB_USER", "CLINICAL_AGENT_DB_PASSWORD", "JWT_SECRET_KEY", "SERVICE_JWT_SECRET_KEY",
            "PATIENT_JWT_SECRET_KEY", "NATIONAL_ID_HASH_KEY", "NATIONAL_ID_ENCRYPTION_KEY", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET", "GROQ_API_KEY", "OPENAI_API_KEY",
            "MCP_JWT_SECRET_KEY", "MCP_BACKEND_SERVICE_JWT_SECRET_KEY")
SPEECH = {"elevenlabs": ("ELEVENLABS_API_KEY", "ELEVENLABS_DEMO_AUTHORIZED"), "deepgram": ("CLINICAL_NOTES_DEEPGRAM_API_KEY", "CLINICAL_NOTES_DEEPGRAM_DEMO_AUTHORIZED")}
# compose.yaml sets these itself, so their value in .env does not matter
COMPOSE_SETS = {"DB_SERVER", "DIAGNOSTIC_STORAGE_DIR", "LIVEKIT_WS_URL", "LIVEKIT_HTTP_URL", "MCP_URL", "STATE_REDIS_URL", "TRUSTED_PROXY_CIDRS", "CORS_ALLOWED_ORIGINS"}
NEEDED_FILES = ("app/main.py", "app/static/consultation/livekit-client.umd.js", "mcp_server/http_server.py", "mcp_server/tools/consultations.py", "agent/medmind/__init__.py",
                "agent/rag_agent/__init__.py", "agent/ai_diagnostics/__init__.py", "Clinical Notes/medscribe/domain/voice.py", "Clinical Notes/medscribe_live/__init__.py",
                "Clinical Notes/medscribe_livekit/engine/consent_gate.py")


SQL_RULE = "MedMind SQL Server is not for the network"


class Stop(SystemExit):
    def __init__(self, text: str) -> None:
        super().__init__("STOP: " + text)


def say(mark: str, text: str) -> None:
    print(f"  {mark:<5} {text}")


def read_env(path: Path) -> dict:
    """The same reader as the Backend's, so a value means the same in both places."""
    try:
        from dotenv import dotenv_values
    except ImportError:
        raise Stop("run this with the Backend's own Python (python-dotenv is missing here)") from None
    if not path.is_file():
        raise Stop(f"{path} was not found")
    return {k: v for k, v in dotenv_values(path, encoding="utf-8-sig").items() if v is not None}


def check_compose() -> None:
    try:
        r = subprocess.run(["docker", "compose", "version", "--short"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        raise Stop("Docker was not found. Install Docker Desktop (Linux containers, WSL 2) and start it") from None
    found = re.search(r"(\d+)\.(\d+)", r.stdout)
    if not found or (int(found[1]), int(found[2])) < (2, 30):
        raise Stop(f"Docker Compose 2.30 or newer is needed (found {r.stdout.strip() or 'none'}). Update Docker Desktop")


def check_files() -> None:
    missing = [f for f in NEEDED_FILES if not (BACKEND / f).is_file()]
    if missing:
        raise Stop("these runtime files are missing in the Backend folder: " + ", ".join(missing))
    if not (BACKEND / "agent/rag_agent/knowledge_base/kb.json").is_file():
        say("note", "agent/rag_agent/knowledge_base/kb.json is missing: medical answers of the chat stay off; consultations are not affected")


def check_settings(env: dict) -> None:
    missing = [n for n in REQUIRED if not env.get(n, "").strip()]
    for role in ("MEDMIND_STT", "MEDMIND_STT_BACKUP"):
        missing += [n for n in SPEECH.get(env.get(role, "").strip().lower(), ()) if not env.get(n, "").strip()]
    if missing:
        raise Stop("Backend/.env has no value for: " + ", ".join(missing))
    if env.get("DB_TRUSTED_CONNECTION", "").strip().lower() in ("1", "true", "yes", "on"):
        raise Stop("DB_TRUSTED_CONNECTION=true: a Linux container cannot use a Windows login. Give the Backend a SQL login (DB_USER, DB_PASSWORD) and set it to false")
    off = [n for n in FLAGS if env.get(n, "").strip().lower() not in ("1", "true", "yes", "on")]
    if off:
        say("note", "switched off in .env: " + ", ".join(off))
    if env["APP_ENV"].strip().lower() != "test":
        say("note", "APP_ENV is not 'test': MEDMIND_TRUST_VERIFIED_TRACK_DEMO and the one-time codes in the Backend's log need APP_ENV=test")
    say("ok", f"settings: {len(REQUIRED)} required names have a value; speech: {env.get('MEDMIND_STT') or 'none'}, backup: {env.get('MEDMIND_STT_BACKUP') or 'none'}")


def lan_address(wanted: str | None) -> str:
    """The address the phone uses. The address of the default route; nothing is sent."""
    if wanted:
        import ipaddress
        if not ipaddress.ip_address(wanted).is_private:
            raise Stop("--ip must be an address of your own network")
        return wanted
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            found = s.getsockname()[0]
        except OSError:
            raise Stop("no network connection. Connect to the Wi-Fi, or give --ip") from None
    others = sorted({a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)} - {found, "127.0.0.1"})
    say("ok", f"Wi-Fi address: {found}" + (f"  (others on this computer: {', '.join(others)}; choose with --ip)" if others else ""))
    return found


def registry_port(instance: str) -> tuple[str | None, bool | None]:
    """(TCP port, TCP switched on) of a SQL Server instance, from the Windows registry; (None, None) when that cannot be read."""
    try:
        import winreg
        root = r"SOFTWARE\Microsoft\Microsoft SQL Server"
        read = lambda key, name: winreg.QueryValueEx(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY), name)[0]  # noqa: E731
        tcp = root + "\\" + read(root + r"\Instance Names\SQL", instance) + r"\MSSQLServer\SuperSocketNetLib\Tcp"
        port = str(read(tcp + r"\IPAll", "TcpPort") or "").split(",")[0].strip() or str(read(tcp + r"\IPAll", "TcpDynamicPorts") or "").split(",")[0].strip()
        return port or None, bool(read(tcp, "Enabled"))
    except (ImportError, OSError):
        return None, None


def sql_address(server: str, port: str | None) -> tuple[str, str, int]:
    """(as the containers write it, host to test from here, port)."""
    text = re.sub(r"^tcp:", "", server.strip(), flags=re.I)
    host, _, given = text.partition(",")
    host, _, instance = host.strip().partition("\\")
    here = host.lower() in (".", "(local)", "localhost", "127.0.0.1", "::1", "") or host.lower() == socket.gethostname().lower()
    enabled = None
    if port or given.strip():
        number = port or given.strip()
    elif here:
        number, enabled = registry_port((instance or "MSSQLSERVER").upper())
        number = number or ("1433" if not instance else None)
    else:
        number = None if instance else "1433"
    if enabled is False:
        raise Stop("SQL Server does not listen on TCP. SQL Server Configuration Manager > SQL Server Network Configuration > Protocols > TCP/IP: Enable; "
                   "IP Addresses > IPAll: TCP Port 1433, TCP Dynamic Ports empty. Then restart the SQL Server service")
    if not number:
        raise Stop("the TCP port of this SQL Server instance is not known. Give it with --sql-port")
    return f"{'host.docker.internal' if here else host},{int(number)}", "127.0.0.1" if here else host, int(number)


def check_sql(env: dict, host: str, port: int) -> None:
    try:
        socket.create_connection((host, port), timeout=4).close()
    except OSError:
        raise Stop(f"nothing answers on TCP port {port}. Is SQL Server running, with TCP/IP enabled on that port (SQL Server Configuration Manager)?") from None
    try:
        import pyodbc
    except ImportError:
        say("note", "pyodbc is missing here: the two SQL logins were not tried")
        return
    brace = lambda v: "{" + v.replace("}", "}}") + "}"  # noqa: E731
    for label, user, password in (("Backend", env["DB_USER"], env["DB_PASSWORD"]), ("Clinical Agent", env["CLINICAL_AGENT_DB_USER"], env["CLINICAL_AGENT_DB_PASSWORD"])):
        try:
            c = pyodbc.connect(f"DRIVER={{{env.get('DB_DRIVER') or 'ODBC Driver 18 for SQL Server'}}};SERVER=tcp:{host},{port};DATABASE={env['DB_NAME']};UID={brace(user)};"
                               f"PWD={brace(password)};Encrypt=yes;TrustServerCertificate=yes", timeout=8, autocommit=True)
            c.execute("SELECT 1").fetchone()
            c.close()
        except pyodbc.Error as error:
            raise Stop(f"the {label}'s SQL login could not open {env['DB_NAME']} over TCP ({error.args[0]}). Containers need SQL Server's mixed authentication mode") from None
    say("ok", f"SQL Server: port {port}, both logins open {env['DB_NAME']}")


SKIP = {"node_modules", ".git", "site-packages", "__pycache__", "venv", ".venv", "generated", "$RECYCLE.BIN"}


class Certificate:
    """A leaf certificate and its own key. A certificate authority is refused: its key could sign any site for every device that trusts it."""

    def __init__(self, cert: bytes, key: bytes, where: str) -> None:
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization as pem

        self.where = where
        try:
            chain = x509.load_pem_x509_certificates(cert)
            secret = pem.load_pem_private_key(key, None)
        except (ValueError, TypeError) as error:
            raise Stop(f"{where}: not a PEM certificate with an unprotected PEM key ({type(error).__name__})") from None
        leaf = chain[0]
        if self.authority(leaf):
            raise Stop(f"{where}: this is a certificate AUTHORITY. Its key must stay where it is. Give the certificate made for the site "
                       "(mkcert's <address>.pem and <address>-key.pem)")
        spki = (pem.Encoding.DER, pem.PublicFormat.SubjectPublicKeyInfo)
        if leaf.public_key().public_bytes(*spki) != secret.public_key().public_bytes(*spki):
            raise Stop(f"{where}: the key does not belong to this certificate")
        try:
            san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            self.names = [str(v) for v in san.get_values_for_type(x509.IPAddress)] + [v.lower() for v in san.get_values_for_type(x509.DNSName)]
        except x509.ExtensionNotFound:
            self.names = []
        self.until = leaf.not_valid_after_utc
        self.mark = leaf.public_bytes(pem.Encoding.DER)
        # written again from what was read, so nothing else in those files comes along
        self.cert = b"".join(c.public_bytes(pem.Encoding.PEM) for c in chain if c.issuer != c.subject)
        self.key = secret.private_bytes(pem.Encoding.PEM, pem.PrivateFormat.PKCS8, pem.NoEncryption())

    @staticmethod
    def authority(cert) -> bool:
        from cryptography import x509
        try:
            return cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
        except x509.ExtensionNotFound:
            return False

    def covers(self, host: str) -> bool:
        return host.lower() in self.names or "*." + host.lower().partition(".")[2] in self.names

    def days(self) -> int:
        return (self.until - datetime.datetime.now(datetime.timezone.utc)).days


def find_certificates(host: str) -> list[Certificate]:
    """Site certificates for this address that lie, with their key, in the folder above Backend. Certificate authorities are passed over."""
    base, found = BACKEND.parent, {}
    for folder, inner, files in os.walk(base):
        inner[:] = [d for d in inner if d not in SKIP] if len(Path(folder).relative_to(base).parts) < 4 else []
        pems = {}
        for name in files:
            path = Path(folder) / name
            if path.suffix.lower() in (".pem", ".crt", ".cer", ".key"):
                try:
                    pems[path] = path.read_bytes() if path.stat().st_size < 100_000 else b""
                except OSError:
                    pass
        for path, data in pems.items():
            for key, secret in pems.items():
                if b"BEGIN CERTIFICATE" in data and b"PRIVATE KEY" in secret:
                    try:
                        c = Certificate(data, secret, f"{path} and {key.name}")
                    except Stop:
                        continue
                    if c.covers(host) and c.days() > 0:
                        found[c.mark] = c
    return list(found.values())


def certificate(cert: str | None, key: str | None, host: str) -> Certificate:
    make = ("Make one on Windows with the mkcert your phone already trusts (its authority stays there):\n"
            f"      mkcert -cert-file medmind.pem -key-file medmind-key.pem {host}\n      python setup.py --cert medmind.pem --key medmind-key.pem")
    if bool(cert) != bool(key):
        raise Stop("--cert and --key belong together")
    last = (OUT / "tls/site.crt", OUT / "tls/site.key")
    if cert:
        try:
            chosen = Certificate(Path(cert).read_bytes(), Path(key).read_bytes(), f"{cert} and {Path(key).name}")
        except OSError as error:
            raise Stop(f"{error.filename} cannot be read") from None
    else:
        found = find_certificates(host)
        if len(found) > 1:
            raise Stop("more than one certificate for this address was found; choose with --cert and --key:\n      " + "\n      ".join(c.where for c in found))
        if found:
            chosen = found[0]
        elif all(p.is_file() for p in last):
            chosen = Certificate(last[0].read_bytes(), last[1].read_bytes(), "the certificate of the last setup")
        else:
            raise Stop(f"no certificate for {host} was found next to the Backend. Give yours with --cert and --key.\n   Without one: {make}")
    if not chosen.covers(host):
        raise Stop(f"{chosen.where}: made for {', '.join(chosen.names) or 'no address'}, not for {host}.\n   If a name in it leads to this computer from the phone too, use --host. "
                   f"Otherwise: {make}")
    if chosen.days() < 1:
        raise Stop(f"{chosen.where}: ends on {chosen.until:%Y-%m-%d}. {make}")
    say("ok", f"HTTPS: {chosen.where}, for {host}, until {chosen.until:%Y-%m-%d}. No certificate authority is used or copied")
    return chosen


def ports_in_use() -> list[str]:
    busy = []
    for kind, port in ((socket.SOCK_STREAM, 443), (socket.SOCK_STREAM, 7881), (socket.SOCK_DGRAM, 7882), (socket.SOCK_STREAM, 8000), (socket.SOCK_STREAM, 9000)):
        with socket.socket(socket.AF_INET, kind) as s:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind(("0.0.0.0", port))
            except OSError:
                busy.append(f"{port}{'/udp' if kind == socket.SOCK_DGRAM else ''}")
    return busy


def our_containers_run() -> bool:
    try:
        r = subprocess.run(["docker", "compose", "ps", "-q", "network"], cwd=HERE, capture_output=True, text=True, timeout=30)
        return r.returncode == 0 and bool(r.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        return False


def write(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode() if isinstance(data, str) else data)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def env_lines(values: dict) -> str:
    for name, value in values.items():
        if "\n" in value or "\r" in value:
            raise Stop(f"{name} has more than one line; a container cannot be given that")
    return "".join(f"{k}={v}\n" for k, v in values.items())


def old_value(name: str) -> str | None:
    path = HERE / ".env"
    found = re.search(rf"^{name}=(.+)$", path.read_text(encoding="utf-8"), re.M) if path.is_file() else None
    return found[1].strip() if found else None


def version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Prepares the MedMind Docker deployment.")
    p.add_argument("--ip"), p.add_argument("--sql-port"), p.add_argument("--cert"), p.add_argument("--key"), p.add_argument("--host")
    a = p.parse_args(argv)
    print("MedMind Docker setup")
    check_compose()
    check_files()
    env = read_env(BACKEND / ".env")
    check_settings(env)
    address, host, port = sql_address(env["DB_SERVER"], a.sql_port)
    check_sql(env, host, port)
    ip = lan_address(a.ip)
    public = a.host or ip
    site = certificate(a.cert, a.key, public)

    if not env.get("STATE_ENCRYPTION_KEY", "").strip():
        with open(BACKEND / ".env", "a", encoding="utf-8", newline="\n") as f:
            f.write("\nSTATE_ENCRYPTION_KEY=" + base64.urlsafe_b64encode(secrets.token_bytes(32)).decode() + "\n")
        say("added", "STATE_ENCRYPTION_KEY to Backend/.env (Redis holds the conversations encrypted with it)")

    moved = {k: LOCAL.sub("host.docker.internal", v) for k, v in env.items() if LOCAL.search(v) and "://" in v and k not in COMPOSE_SETS and not k.startswith("MCP_")}
    moved.setdefault("DIAGNOSTIC_AGENT_URL", env.get("DIAGNOSTIC_AGENT_URL") or "http://host.docker.internal:9100")
    write(OUT / "backend.env", env_lines(moved))
    mcp = {k: v for k, v in env.items() if k.startswith("MCP_") and k not in ("MCP_URL", "MCP_BACKEND_BASE_URL", "MCP_AUTH_MODE", "MCP_HOST", "MCP_PORT")}
    for folder in ("diagnostics", "mail_outbox"):
        (BACKEND / "data" / folder).mkdir(parents=True, exist_ok=True)
    images = Path(env.get("DIAGNOSTIC_STORAGE_DIR", "").strip() or "data/diagnostics")
    images = {} if images == Path("data/diagnostics") else {"DIAGNOSTICS_DIR": (images if images.is_absolute() else BACKEND / images).as_posix()}
    write(OUT / "mcp.env", env_lines({"APP_ENV": env["APP_ENV"], **mcp}))
    write(OUT / "livekit.env", env_lines({"LIVEKIT_KEYS": f"{env['LIVEKIT_API_KEY'].strip()}: {env['LIVEKIT_API_SECRET'].strip()}"}))
    write(OUT / "tls/site.crt", site.cert), write(OUT / "tls/site.key", site.key)
    write(HERE / ".env", "# Written by setup.py. Not in Git.\n" + env_lines({
        "LAN_IP": ip, "PUBLIC_HOST": public, "DB_SERVER": address, "REDIS_PASSWORD": old_value("REDIS_PASSWORD") or secrets.token_hex(24), **images}))
    pins = dict(re.findall(r"^([A-Za-z0-9_.-]+)==(\S+)$", (HERE / "constraints.txt").read_text() + (HERE / "requirements.txt").read_text(), re.M))
    differ = [f"{n} {pins[n]} (here {version(n)})" for n in ("livekit", "livekit-api", "redis", "python-multipart", "pyjwt", "multidict", "protobuf", "groq", "openai", "websockets", "httpx", "fastapi", "pydantic",
              "sqlalchemy", "pyodbc", "mcp", "langchain-openai", "langchain-mcp-adapters")
              if n in pins and version(n) not in (None, pins[n])]
    if differ:
        say("note", "package versions in the image that differ from this environment: " + ", ".join(differ))
    else:
        say("ok", "package versions: the image has the ones of this environment")
    say("ok", "written: docker/.env, docker/generated")

    if not our_containers_run() and (busy := ports_in_use()):
        say("busy", "ports " + ", ".join(busy) + " are in use. Stop the Backend, MCP server, Caddy and LiveKit you started by hand")
    if shutil.which("netsh"):
        table = subprocess.run(["netsh", "interface", "portproxy", "show", "v4tov4"], capture_output=True, text=True).stdout
        old = [m for m in re.findall(r"^(\S+)\s+(\d+)\s+\S+\s+\d+\s*$", table, re.M) if m[0] != "127.0.0.1"]
        for listen, number in old:
            say("busy", f"an old forwarding rule opens port {number} to the network. If it was for MedMind, as administrator: netsh interface portproxy delete v4tov4 listenaddress={listen} listenport={number}")
    allow = "New-NetFirewallRule -Direction Inbound -Action Allow -Profile Private -RemoteAddress LocalSubnet"
    block = "New-NetFirewallRule -Direction Inbound -Action Block -Profile Any"
    print("\nOnce, in PowerShell as administrator:"
          f"\n  {allow} -DisplayName 'MedMind patient page and call' -Protocol TCP -LocalPort 443,7881"
          f"\n  {allow} -DisplayName 'MedMind call audio' -Protocol UDP -LocalPort 7882")
    if host == "127.0.0.1":
        print(f"  {block} -DisplayName '{SQL_RULE}' -Protocol TCP -LocalPort {port}"
              f"\n  {block} -DisplayName '{SQL_RULE} (browser)' -Protocol UDP -LocalPort 1434")
    print("\nThen, in this folder:  docker compose up -d --build   and   python check.py"
          "\n  Doctor, on this computer:  http://127.0.0.1:8000/consultation-ui/doctor"
          f"\n  Patient, on the phone:     https://{public}/consultation-ui/patient  (opened by the patient's link)")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
