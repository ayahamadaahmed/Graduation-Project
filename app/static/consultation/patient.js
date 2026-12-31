"use strict";
(() => {
  const { $, api, log, joinRoom, renderParticipants } = MM;
  let room = null, cred = null;
  const pill = (id, text, on) => { const e = $(id); e.textContent = text; e.className = "pill" + (on === true ? " on" : on === false ? " off" : ""); };
  const guard = (fn) => async (ev) => { try { await fn(ev); } catch (e) { log("✗ " + e.message); } };

  function load() {
    const q = new URLSearchParams(location.hash.replace(/^#/, ""));
    // #c=<consultation>&t=<the patient's own account token> (the portal's way: no service credential in a browser), or the older phone link c, s, p
    cred = q.get("c") && q.get("t") ? { cid: q.get("c"), account: q.get("t") }
      : q.get("c") && q.get("s") && q.get("p") ? { cid: q.get("c"), service: q.get("s"), patient: q.get("p") } : null;
    history.replaceState(null, "", location.pathname);                   // the credentials leave the address bar and the history at once
    $("who").textContent = cred ? "link loaded" : "no valid link (open the page from your link)";
    $("who").className = "pill" + (cred ? " on" : " off");
  }
  const hdr = () => cred.account ? { Authorization: "Bearer " + cred.account }
    : { Authorization: "Bearer " + cred.service, "X-Patient-Credential": cred.patient };
  const base = () => (cred.account ? "/patient/consultations/" : "/patient-consultations/") + encodeURIComponent(cred.cid);
  const state = () => cred.account ? api("GET", base(), hdr()) : api("POST", base() + "/state", hdr(), {});

  async function poll() {
    if (!cred) return;
    try {
      const s = await state();
      if (!s || typeof s.status !== "string" || typeof s.doctor !== "string" ||
          typeof s.patient !== "string" || typeof s.recording_authorized !== "boolean") {
        const error = new Error("Unexpected state response"); error.code = "INVALID_STATE_RESPONSE"; throw error;
      }
      pill("s-status", "session: " + s.status, s.status === "open");
      pill("s-doc", "doctor: " + s.doctor, s.doctor === "granted");
      pill("s-pat", "you: " + s.patient, s.patient === "granted");
      pill("s-rec", s.recording_authorized ? "AI listening: YES (both agreed)" : "AI listening: NO", s.recording_authorized);
    } catch (e) {
      pill("s-status", "session: " + (e.code || "STATE_UNAVAILABLE"), false);
      pill("s-doc", "doctor: unknown", false);
      pill("s-pat", "you: unknown", false);
      pill("s-rec", "AI listening: unknown", false);
    }
  }
  $("reload").onclick = () => { load(); poll(); };
  $("agree").onclick = guard(async () => { await api("POST", base() + "/consent", hdr(), { action: "granted" }); log("you agreed"); await poll(); });
  $("withdraw").onclick = guard(async () => { await api("POST", base() + "/consent", hdr(), { action: "withdrawn" }); log("you withdrew your agreement"); await poll(); });
  $("join").onclick = guard(async () => {
    if (room || $("join").disabled) return;
    $("join").disabled = true;
    try {
      const join = await api("POST", base() + "/room-token", hdr(), {});
      const joined = await joinRoom(join, renderParticipants);
      room = joined;
      const disconnected = () => {
        if (room !== joined) return;
        room = null;
        $("join").disabled = false;
        $("leave").disabled = true;
      };
      joined.on("disconnected", disconnected);
      if (joined.state === "disconnected") { disconnected(); return; }
      $("leave").disabled = false;
      log("you joined the call (microphone on). Nothing is transcribed until you agree.");
    } catch (e) { $("join").disabled = false; throw e; }
  });
  $("leave").onclick = guard(async () => { if (room) await room.disconnect(); room = null; $("join").disabled = false; $("leave").disabled = true; });
  load(); poll(); setInterval(poll, 3000);
})();
