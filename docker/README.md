# MedMind in Docker: the online consultation

    docker compose up -d --build

starts Redis, LiveKit, the Backend (with the Clinical Notes agent inside it), the MCP server and Caddy. SQL Server stays on Windows with the same database: nothing here
creates, changes or migrates one. The other agents are in the image only because the Backend imports them.

## Who can reach what

    Wi-Fi ── https/wss 443 ──> Caddy ──> Backend     the patient's page and four patient routes, nothing else
                                    └──> LiveKit     call signalling, only with a room token
    Wi-Fi ── udp 7882, tcp 7881 ───────> LiveKit     the call's audio (TCP only when UDP does not get through)
    this computer ── 127.0.0.1:8000 ───> Backend     the doctor's page, the whole API
    this computer ── 127.0.0.1:9000 ───> MCP         your local agents, each with its MCP token
    inside only                          Redis, plain LiveKit (7880), Backend -> SQL Server

On the Wi-Fi address these exist, and every other path is *not found*, staff sign-in, staff APIs, documentation and the doctor's page included:

| | |
|---|---|
| `GET` | `/consultation-ui/patient`, its `patient.js`, `common.js`, `style.css`, `livekit-client.umd.js` |
| `GET` | `/api/v1/patient/consultations`, `/api/v1/patient/consultations/{id}` |
| `POST` | `/api/v1/patient/consultations/{id}/consent`, `/room-token` |
| `GET` | `/rtc`, `/rtc/v1` and their `/validate` (LiveKit) |

The list is in `Caddyfile`. So the doctor sits at the computer that runs Docker. A doctor on another device, or a patient sign-in page on the phone, needs an entry there first.

## Once

1. **Docker Desktop** with WSL 2, up to date (Compose 2.30 or newer). Settings > General > *Start Docker Desktop when you sign in*.
2. **SQL Server over TCP.** SQL Server Configuration Manager > Protocols > TCP/IP: *Enabled*; IP Addresses > IPAll > TCP Port `1433`; restart the SQL Server service.
   Containers use the SQL logins you already have (`DB_USER`, `CLINICAL_AGENT_DB_USER`), so mixed authentication must be on.
3. **Stop** the Backend, MCP server, Caddy, LiveKit and Redis you start by hand.
4. **Prepare**, with the Backend's own Python, in the `docker` folder:

       python setup.py                                             # finds your certificate when it lies near the Backend folder
       python setup.py --cert <site>.pem --key <site>-key.pem      # or say where it is

   It takes the HTTPS certificate you already use for the Wi-Fi address, and its key. It refuses a certificate authority, so mkcert's `rootCA-key.pem` stays where it is. Your
   devices trust the page as before. It also checks the settings, both SQL logins and the ports, stops with the reason when something is missing, and prints no secret.
   When the certificate does not cover the present address, make one on Windows (the authority is used there, by mkcert, and copied nowhere):

       mkcert -cert-file medmind.pem -key-file medmind-key.pem <LAN_IP>
5. **Firewall**: `setup.py` prints four commands for PowerShell as administrator. Two let the *local subnet* reach 443/tcp, 7881/tcp and 7882/udp on *Private* networks. Two block
   SQL Server's port and 1434/udp from every network; programs on this computer, Docker included, still reach it. Remove older rules that opened 1433, 6379, 7880, 8000 or 9000.

   If Windows once asked about Docker Desktop and the answer was *Cancel*, a blocking rule named *Docker Desktop Backend* wins over these: delete it. If the answer was
   *Allow*, that rule lets Docker's ports in from any address; only the three ports above are published to the network, so nothing more becomes reachable.

## Every day

Nothing: the containers start with Docker Desktop. By hand:

| | |
|---|---|
| start, or rebuild after a code change | `docker compose up -d --build` |
| check everything | `python check.py` |
| what happened | `docker compose logs -f backend` (one-time codes appear here with `PATIENT_OTP_DELIVERY=console`) |
| restart the Backend | `docker compose restart backend` |
| stop | `docker compose down` |
| **after a change in `Backend/.env`, or a new Wi-Fi address** | `python setup.py`, then `docker compose up -d --force-recreate` |

A fixed address for the laptop in the router (DHCP reservation) saves the last one. The certificate must cover the new address. Never use `down -v`: it deletes the open chats.

## The call between two devices

Same Wi-Fi, headphones, a fictional patient, a confirmed online appointment for now.

1. `python check.py` ends with *All good*.
2. Put the new `acceptance.py` into the go-live folder (it only learned a separate address for the phone), then in PowerShell:

       $env:MEDMIND_PHONE_URL = "https://<LAN_IP>"
       Gate accept --appointment <id> --patient <id>

3. Doctor, on this computer: `http://127.0.0.1:8000/consultation-ui/doctor`. Phone: the patient's link that the tool copies. No certificate warning.
4. When it asks for a stop and a start of the Backend: `docker compose stop backend`, then `docker compose start backend`.

## When something fails

| Sign | Cause |
|---|---|
| `backend` stays *unhealthy* or restarts | SQL Server is off, or a setting was refused: `docker compose logs backend` names it |
| `ports are not available` | something started by hand still holds it, or an old rule: `netsh interface portproxy show all` |
| the page opens on this computer, not on the phone | firewall, *Public* Wi-Fi profile, or a router that separates its clients |
| both join but hear nothing | UDP 7882 and TCP 7881 are blocked, or the Wi-Fi address changed: `python check.py` |

## Going back

`docker compose down`, then start the services by hand as before. Nothing outside this folder was changed, except `STATE_ENCRYPTION_KEY` in `.env` if it was missing.

## Good to know

* Images: `livekit/livekit-server:v1.13.11`, `caddy:2.11.4`, `redis:7.4.12-alpine`, `python:3.11.15-slim-bookworm`. Python packages: `requirements.txt` with every version in `constraints.txt`.
* Test e-mails (`ACCOUNT_MAIL_MODE=test_outbox`) are now written to `Backend/data/mail_outbox`.
* The certificate's key is mounted read-only into Caddy alone.
* `generated/` and `.env` hold keys. They are in `.gitignore`, and no image contains them.
* The medical search of the chat works on your knowledge base by words only: the BGE-M3 model (several GB) is not in the image. The embeddings in `data/medkb_qdrant` are not
  mounted, so Docker cannot change them.
* `MEDMIND_TRUST_VERIFIED_TRACK_DEMO=1` is set here for the synthetic demo. It works only with `APP_ENV=test`; unclear lines still wait for the doctor, and so does every note.
