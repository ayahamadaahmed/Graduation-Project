"""Is the deployment right? Run on the computer that runs Docker, after ``docker compose up -d --build``. It reads only; it creates no consultation.

    python docker/check.py [--tenant clinic-001]"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SQL_RULE = "MedMind SQL Server is not for the network"
OPEN = tuple("/consultation-ui/" + f for f in ("patient", "patient.js", "common.js", "style.css", "livekit-client.umd.js"))
CLOSED = ("/", "/docs", "/openapi.json", "/health", "/health/live", "/consultation-ui/doctor", "/consultation-ui/doctor.js", "/api/v1/auth/login", "/api/v1/staff/consultation-sessions/1",
          "/api/v1/staff/patients/1/clinical-notes", "/api/v1/patient-consultations/1/state", "/api/v1/appointments", "/api/v1/patient/consultations/../../staff/patients",
          "/api/v1/patient/consultations/..%2f..%2fstaff%2fpatients", "/mcp", "/twirp/livekit.RoomService/ListRooms")
SERVICES = ("network", "redis", "livekit", "backend", "mcp", "caddy")
failed = 0

INSIDE = r'''
import asyncio, json, os, sys
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
from mcp_server.config import get_mcp_settings
from mcp_server.mcp_auth import create_mcp_token
from mcp_server.mcp_http_guard import TOOL_SCOPES
import httpx
tenant, s = sys.argv[1], get_mcp_settings()
URL = "http://127.0.0.1:9000/mcp"
def headers(*scopes):
    t = create_mcp_token(caller="docker-check", scopes=scopes, tenants=[tenant], secret=s.jwt_secret_key.get_secret_value(), issuer=s.jwt_issuer, audience=s.jwt_audience)
    return {"Authorization": "Bearer " + t, "X-Tenant-ID": tenant}
async def main():
    out = {}
    async with streamablehttp_client(URL, headers=headers("catalog:read", "global:read", "consultation:read")) as (r, w, _):
        async with ClientSession(r, w) as c:
            await c.initialize()
            names = {t.name for t in (await c.list_tools()).tools}
            out["same_tools"] = set(TOOL_SCOPES) <= names
            out["tools"] = len(TOOL_SCOPES)
            for tool, args in (("get_provider_info", {}), ("list_global_providers", {"org_type": "clinic"})):
                a = await c.call_tool(tool, args)
                out[tool] = "ok" if not a.isError else a.content[0].text[:160]
            a = await c.call_tool("get_my_consultation_status", {"consultation_id": 1, "patient_credential": "not-a-credential"})
            out["status_without_credential_refused"] = bool(a.isError)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_my_consultation_status", "arguments": {"consultation_id": 1}}}
    accept = {"Accept": "application/json, text/event-stream"}
    out["no_token"] = httpx.post(URL, json=body, headers=accept).status_code
    out["booking_token"] = httpx.post(URL, json=body, headers={**accept, **headers("booking:read", "patients:verify")}).status_code
    print("RESULT " + json.dumps(out))
asyncio.run(main())
'''


def show(good: bool, text: str) -> None:
    global failed
    failed += not good
    print(f"  {'ok' if good else 'FAIL':<5} {text}")


def compose(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", "compose", *args], cwd=HERE, input=stdin, capture_output=True, text=True, encoding="utf-8")


def fetch(url: str, context: ssl.SSLContext | None = None) -> tuple[int, str]:
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context)).open(url, timeout=15) as r:
            return r.status, r.read(4000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def reachable(host: str, port: int) -> bool:
    try:
        socket.create_connection((host, port), timeout=2).close()
        return True
    except OSError:
        return False


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--tenant", default="clinic-001")
    tenant = p.parse_args().tenant
    settings = (HERE / ".env").read_text(encoding="utf-8")
    ip, public = (re.search(rf"^{n}=(.+)$", settings, re.M)[1].strip() for n in ("LAN_IP", "PUBLIC_HOST"))
    print("Containers")
    for _ in range(30):                                                # just started: give the health checks up to a minute
        rows = {}
        for line in compose("ps", "-a", "--format", "json").stdout.splitlines():
            for row in (lambda v: v if isinstance(v, list) else [v])(json.loads(line)):
                rows[row["Service"]] = row
        if not any(row.get("Health") == "starting" for row in rows.values()):
            break
        time.sleep(2)
    for name in SERVICES:
        row = rows.get(name, {})
        show(row.get("State") == "running" and row.get("Health", "") in ("healthy", ""), f"{name}: {row.get('State', 'not there')} {row.get('Health', '')}")
    show(sorted(rows) == sorted(SERVICES), "no other service")

    print("Address")
    here = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9)), here.add(s.getsockname()[0])
        except OSError:
            pass
    show(ip in here, f"{ip} is an address of this computer" if ip in here else f"{ip} is no longer an address of this computer: run setup.py and docker compose up -d again")

    print("On this computer")
    local = "http://127.0.0.1:8000"
    try:
        show(fetch(f"{local}/consultation-ui/doctor")[0] == 200, f"the doctor's page: {local}/consultation-ui/doctor")
        status, body = fetch(f"{local}/health")
        show(status == 200, "SQL Server: " + (f"connected to {json.loads(body).get('database_name')}" if status == 200 else "not connected"))
    except OSError as error:
        show(False, f"{local} does not answer ({type(error).__name__})")

    print(f"On the Wi-Fi, https://{public}")
    site, context = f"https://{public}", ssl.create_default_context()
    try:
        fetch(f"{site}/", context)
        show(True, "this computer trusts the certificate")
    except urllib.error.URLError as error:
        show(False, "the certificate is not trusted on this computer (is mkcert's authority installed here?)" if "CERTIFICATE" in str(error).upper() else f"no answer: {error.reason}")
        context = ssl._create_unverified_context()                     # for the checks below: this computer's own address, nothing secret is sent
    try:
        show(all(fetch(site + p, context)[0] == 200 for p in OPEN), "the patient's page and its files open")
        show(fetch(f"{site}/api/v1/patient/consultations", context)[0] == 401, "the patient's consultations ask for a sign-in")
        show(fetch(f"{site}/rtc/validate", context)[0] == 401, "LiveKit refuses a call without a room token")
        found = [p for p in CLOSED if fetch(site + p, context)[0] != 404]
        show(not found, "staff pages, staff APIs, sign-in, documentation, health and LiveKit's administration are not there" + (f": {found}" if found else ""))
    except OSError as error:
        show(False, f"{site} does not answer ({type(error).__name__})")
    for name, port in (("Backend", 8000), ("MCP server", 9000), ("LiveKit without encryption", 7880), ("Redis", 6379)):
        show(not reachable(ip, port), f"{name}: port {port} is closed on {ip}")
    sql = re.search(r"^DB_SERVER=host\.docker\.internal,(\d+)$", settings, re.M)
    if sql and shutil.which("powershell"):
        ask = f"(Get-NetFirewallRule -DisplayName '{SQL_RULE}' -ErrorAction SilentlyContinue | Where-Object {{ $_.Enabled -eq 'True' -and $_.Action -eq 'Block' }} | Measure-Object).Count"
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True)
        show(r.stdout.strip() not in ("", "0"), f"SQL Server: the firewall blocks port {sql[1]} from the network" + ("" if r.stdout.strip() not in ("", "0") else " (the rule is missing: setup.py prints it)"))

    print("MCP")
    r = compose("exec", "-T", "mcp", "python", "-", tenant, stdin=INSIDE)
    found = re.search(r"^RESULT (.+)$", r.stdout, re.M)
    if not found:
        show(False, "the MCP check could not run: " + (r.stderr.strip().splitlines() or ["no answer"])[-1][:200])
    else:
        a = json.loads(found[1])
        show(a["same_tools"], f"all {a['tools']} authorized tools are there")
        show(a["get_provider_info"] == "ok", f"get_provider_info for {tenant}: {a['get_provider_info']}")
        show(a["list_global_providers"] == "ok", f"list_global_providers: {a['list_global_providers']}")
        show(a["no_token"] == 401, "no token: refused")
        show(a["booking_token"] == 403, "a booking agent's token cannot ask about consultations")
        show(a["status_without_credential_refused"], "a consultation without the patient's own credential: refused")

    print("\nAll good. The next step is the call between two devices (README)." if not failed else f"\n{failed} problem(s). 'docker compose logs <service>' says more.")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
