// MedMind consultation test pages: shared helpers. SYNTHETIC DATA ONLY while testing. No credential is ever put in a URL, a log or browser storage:
// tokens live in this tab's memory (or the URL FRAGMENT, which a browser never sends to a server) and are cleared with the tab.
"use strict";
const MM = (() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const AGENT_NAME = "MedMind Clinical Notes AI";

  async function api(method, path, headers, body) {
    let res;
    try {
      res = await fetch("/api/v1" + path, {
        method, headers: Object.assign({ "Content-Type": "application/json" }, headers), body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (_) {
      const err = new Error("Connection unavailable");
      err.code = "NETWORK_UNAVAILABLE";
      throw err;
    }
    let data = null;
    try { data = await res.json(); } catch (_) { /* an empty body */ }
    if (!res.ok) {
      const d = (data && data.detail) || {};
      const err = new Error((d.code || "ERROR") + (d.message ? ": " + d.message : ""));
      err.status = res.status; err.code = d.code || "ERROR";
      throw err;
    }
    return data;
  }

  function log(msg) {
    const el = $("log");
    if (el) { el.textContent = new Date().toLocaleTimeString() + "  " + msg + "\n" + el.textContent.slice(0, 4000); }
  }

  // livekit-client: loaded from a pinned CDN build by the page itself (see the <script> tag); this only checks it is there.
  function lk() {
    if (!window.LivekitClient) throw new Error("The LiveKit client script did not load (check the network / the CDN).");
    return window.LivekitClient;
  }

  // One connection: joins with the token the Backend issued, publishes this person's microphone, lists who is in the room.
  async function joinRoom(join, onParticipants) {
    const L = lk();
    const captureOptions = { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 };
    const room = new L.Room({ adaptiveStream: false, dynacast: false });
    // Remote audio must be attached to a playback element, not just subscribed.
    const audioElements = new Map(); // Track SID -> { track, element }
    let micEnabled = false;
    let disposed = false;
    const panel = document.createElement("div");
    const enable = document.createElement("button");
    enable.type = "button";
    enable.textContent = "Enable incoming audio";
    panel.appendChild(enable);
    const mic = document.createElement("button");
    mic.type = "button";
    mic.textContent = "Mute microphone";
    mic.disabled = true;
    panel.appendChild(mic);
    $("people").after(panel);
    $("mm-connection-status")?.remove();
    const connection = document.createElement("p");
    connection.id = "mm-connection-status";
    connection.setAttribute("role", "status");
    connection.textContent = "Call connection: connecting";
    $("people").after(connection);
    const showConnection = (state) => {
      connection.textContent = "Call connection: " + state;
      if (state === "reconnecting") log("Call reconnecting; audio may be interrupted.");
    };
    room.on("connectionStateChanged", showConnection);
    function removeAudio(key) {
      const entry = audioElements.get(key);
      if (!entry) return;
      audioElements.delete(key);
      try { entry.track.detach(entry.element); }
      finally { entry.element.pause(); entry.element.remove(); }
    }
    function attachAudio(track, publication, participant) {
      if (disposed || track.kind !== "audio" || track.isLocal || participant === room.localParticipant) return;
      const key = (publication && publication.trackSid) || track.sid || track;
      const existing = audioElements.get(key);
      if (existing && existing.track === track) return;
      if (existing) removeAudio(key);
      // The same object must not be attached under two different keys.
      for (const entry of audioElements.values()) if (entry.track === track) return;
      const element = document.createElement("audio");
      element.autoplay = true;
      element.controls = true;
      element.volume = 0.5;
      element.setAttribute("aria-label", "Incoming participant audio");
      track.attach(element);
      audioElements.set(key, { track, element });
      panel.appendChild(element);
      log("remote audio track attached (one playback per track)");
      element.play().catch(() => log("Audio playback blocked; click Enable incoming audio."));
    }
    function detachAudio(track) {
      for (const [key, entry] of audioElements) {
        if (entry.track === track) removeAudio(key);
      }
    }
    function cleanupAudio() {
      disposed = true;
      mic.disabled = true;
      for (const key of audioElements.keys()) removeAudio(key);
      panel.remove();
    }
    function reportCapture(publication) {
      const track = publication && publication.track && publication.track.mediaStreamTrack;
      const s = track && track.getSettings ? track.getSettings() : {};
      const show = (key) => s[key] === undefined ? "not reported" : String(s[key]);
      log("MIC SETTINGS: echoCancellation=" + show("echoCancellation") +
          ", noiseSuppression=" + show("noiseSuppression") +
          ", autoGainControl=" + show("autoGainControl") +
          ", channelCount=" + show("channelCount"));
    }
    mic.onclick = async () => {
      mic.disabled = true;
      try {
        const next = !micEnabled;
        const publication = await room.localParticipant.setMicrophoneEnabled(next, captureOptions);
        micEnabled = next;
        mic.textContent = next ? "Mute microphone" : "Unmute microphone";
        log(next ? "microphone unmuted" : "microphone muted");
        if (next) reportCapture(publication);
      } catch (_) { log("Could not change microphone state."); }
      finally { if (!disposed) mic.disabled = false; }
    };
    enable.onclick = async () => {
      try {
        await room.startAudio();
        await Promise.all(Array.from(audioElements.values(), entry => entry.element.play()));
        log("incoming audio playback enabled");
      } catch (_) { log("Audio playback unavailable; check browser sound settings."); }
    };
    room.on("trackSubscribed", attachAudio);
    room.on("trackUnsubscribed", detachAudio);
    room.on("disconnected", cleanupAudio);
    const refresh = () => {
      if (disposed) { onParticipants([]); return; }
      const rows = [{ name: "You", agent: false, speaking: false }];
      room.remoteParticipants.forEach((p) => rows.push({ name: p.name || "participant", agent: (p.name || "") === AGENT_NAME, speaking: p.isSpeaking }));
      onParticipants(rows);
    };
    ["participantConnected", "participantDisconnected", "activeSpeakersChanged", "trackSubscribed", "connectionStateChanged"].forEach((e) => room.on(e, refresh));
    room.on("disconnected", () => {
      showConnection("disconnected - rejoin only if the server is available");
      log("Call disconnected; audio stopped.");
      onParticipants([]);
    });
    try {
      await room.connect(join.ws_url, join.token);
      const publication = await room.localParticipant.setMicrophoneEnabled(true, captureOptions);
      micEnabled = true;
      mic.disabled = false;
      reportCapture(publication);
      showConnection(room.state);
    } catch (error) {
      try { await room.disconnect(); } finally { cleanupAudio(); }
      throw error;
    }
    refresh();
    return room;
  }

  function renderParticipants(rows) {
    $("people").innerHTML = rows.map((r) =>
      `<li class="${r.agent ? "agent" : ""}${r.speaking ? " speaking" : ""}">${esc(r.name)}${r.agent ? ' <span class="tag">AI participant</span>' : ""}</li>`).join("");
  }

  return { $, esc, api, log, joinRoom, renderParticipants, AGENT_NAME };
})();
