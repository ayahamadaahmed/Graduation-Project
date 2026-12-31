"use strict";
(() => {
  const { $, esc, api, log, joinRoom, renderParticipants } = MM;
  let room = null, timer = null, revision = null;
  const auth = () => ({ Authorization: "Bearer " + $("token").value.trim() });
  const base = () => "/staff/consultation-sessions/" + encodeURIComponent($("cid").value.trim());
  const pill = (id, text, on) => { const e = $(id); e.textContent = text; e.className = "pill" + (on === true ? " on" : on === false ? " off" : ""); };
  const guard = (fn) => async (ev) => { try { await fn(ev); } catch (e) { log("✗ " + e.message); } };

  async function poll() {
    if (!$("cid").value.trim() || !$("token").value.trim()) return;
    try {
      const s = await api("GET", base(), auth());
      if (!s || typeof s.status !== "string" || !s.consent ||
          typeof s.consent.recording_authorized !== "boolean") {
        const error = new Error("Unexpected state response"); error.code = "INVALID_STATE_RESPONSE"; throw error;
      }
      revision = s.revision;
      pill("s-status", "session: " + s.status, s.status === "open");
      pill("s-doc", "doctor consent: " + s.consent.doctor, s.consent.doctor === "granted");
      pill("s-pat", "patient consent: " + s.consent.patient, s.consent.patient === "granted");
      pill("s-rec", s.consent.recording_authorized ? "recording: ON (both consented)" : "recording: OFF", s.consent.recording_authorized);
    } catch (e) {
      pill("s-status", "session: " + (e.code || "STATE_UNAVAILABLE"), false);
      pill("s-doc", "doctor consent: unknown", false);
      pill("s-pat", "patient consent: unknown", false);
      pill("s-rec", "recording: unknown", false);
    }
    try {
      const t = await api("GET", base() + "/transcript", auth());
      $("complete").textContent = t.completeness ? "Completeness: " + JSON.stringify(t.completeness) : "Completeness: not reported yet";
      $("lines").innerHTML = t.lines.map((l) => {
        const auto = l.speaker_status !== "confirmed_by_doctor" && l.speaker !== "unknown";
        const who = l.speaker === "unknown" ? `<span class="unknown">unknown (${esc(l.unknown_reason || "no voice evidence")})</span>`
          : esc(l.speaker) + (auto ? " <i>(automatic)</i>" : " ✓");
        return `<tr><td>${l.utterance_seq}</td><td>${who}</td><td>${esc(l.text)}${l.text_edited ? " <i>(edited)</i>" : ""}</td>` +
          `<td><button data-seq="${l.utterance_seq}" data-role="doctor">Doctor</button><button data-seq="${l.utterance_seq}" data-role="patient">Patient</button></td></tr>`;
      }).join("");
    } catch (_) { /* before the first line, or the room routes are off */ }
  }

  $("lines").addEventListener("click", guard(async (ev) => {
    const b = ev.target.closest("button[data-seq]"); if (!b) return;
    await api("POST", base() + "/transcript/" + b.dataset.seq + "/correct", auth(), { role: b.dataset.role });
    log("speaker of line " + b.dataset.seq + " set to " + b.dataset.role); await poll();
  }));
  $("open").onclick = guard(async () => {
    const s = await api("POST", "/staff/consultation-sessions", auth(), { appointment_id: $("appt").value.trim(), patient_id: $("pat").value.trim() });
    $("cid").value = s.consultation_id; log("session opened"); await poll();
  });
  $("consent").onclick = guard(async () => { await api("POST", base() + "/doctor-consent", auth(), { action: "granted" }); log("you consented"); await poll(); });
  $("withdraw").onclick = guard(async () => { await api("POST", base() + "/doctor-consent", auth(), { action: "withdrawn" }); log("you withdrew your consent"); await poll(); });
  $("join").onclick = guard(async () => {
    if (room || $("join").disabled) return;
    $("join").disabled = true;
    try {
      const join = await api("POST", base() + "/room-token", auth());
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
      log("joined the room (microphone on); the AI assistant is listed once it is in");
    } catch (e) { $("join").disabled = false; throw e; }
  });
  $("leave").onclick = guard(async () => { if (room) await room.disconnect(); room = null; $("join").disabled = false; $("leave").disabled = true; });
  $("close").onclick = guard(async () => {
    await poll();
    if (revision === null) throw new Error("load the session first");
    if (!confirm("End this consultation? Recording stops and the room closes.")) return;
    await api("POST", base() + "/close", auth(), { expected_revision: revision, outcome: "closed" });
    if (room) await room.disconnect(); room = null; log("consultation ended"); await poll();
  });
  timer = setInterval(poll, 3000);
})();
