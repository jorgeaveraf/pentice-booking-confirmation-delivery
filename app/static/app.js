"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const STORAGE_KEY = "pentice-demo-session-v1";
  const modes = {
    normal: { title: "A straightforward delivery.", copy: "The guest is online. Expected result: one confirmation, with delivery confirmed.", action: "Send confirmation" },
    offline: { title: "Save now. Deliver when the guest returns.", copy: "The guest starts offline. The booking waits without delivery attempts. You’ll reconnect them to finish.", action: "Save with guest offline" },
    lost: { title: "The first reply gets lost. The contact stays changeable.", copy: "The confirmation is prepared privately. If its reply is lost, you can still change the contact. Only the confirmed destination receives one copy.", action: "Send with a lost reply" }
  };
  const text = (id, value) => { const node = $(id); if (node && node.textContent !== String(value ?? "")) node.textContent = String(value ?? ""); };
  const isConfirmed = record => record?.status === "ACKED";
  const freshSession = () => ({ version: 1, ids: [], records: {}, modes: {}, focus: "" });
  function loadSession() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
      if (saved?.version === 1 && Array.isArray(saved.ids) && saved.ids.every(id => typeof id === "string") && saved.records && saved.modes) return saved;
    } catch { /* Storage may be unavailable; the live demo still works. */ }
    return freshSession();
  }
  let session = loadSession();
  let state = null;
  let focusId = session.focus || "";
  let inspectId = "";
  let mode = "normal";
  let scope = "session";
  let historyOffset = 0;
  let available = false;
  let busy = false;
  let refreshing = null;
  let delay = 1000;
  let toastTimer;
  let lastSessionJson = "";
  let lastActivitySignature = "";
  let firstRead = true;
  let referenceEdited = false;
  let contactEditing = false;
  let contactVersion = 1;
  let previousOutage = false;
  const records = new Map(Object.entries(session.records));
  const receipts = new Map();
  const notifyIds = new Set(session.ids.filter(id => !isConfirmed(records.get(id))));
  const announced = new Set();

  function saveSession() {
    session.focus = session.ids.includes(focusId) ? focusId : "";
    session.records = Object.fromEntries(session.ids.filter(id => records.has(id)).map(id => [id, records.get(id)]));
    const serialized = JSON.stringify(session);
    if (serialized === lastSessionJson) return;
    try { localStorage.setItem(STORAGE_KEY, serialized); lastSessionJson = serialized; } catch { /* In-memory counters remain usable. */ }
  }
  function showToast(title, copy) {
    clearTimeout(toastTimer);
    text("toast-title", title); text("toast-copy", copy);
    $("toast").hidden = false;
    toastTimer = setTimeout(() => { $("toast").hidden = true; }, 6000);
  }
  function message(value = "", error = false) {
    text("booking-message", value);
    $("booking-message").dataset.kind = error ? "error" : "info";
  }
  function when(value) {
    if (!value) return "Waiting";
    const date = new Date(typeof value === "number" ? value * 1000 : value);
    return Number.isNaN(date.getTime()) ? "Unavailable" : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
  }
  function copies(record) { return receipts.has(record?.deliveryId) || isConfirmed(record) ? 1 : 0; }
  function status(record) { return isConfirmed(record) ? "Confirmed" : copies(record) ? "Awaiting reply" : "Waiting"; }
  function currentRecord() { return records.get(focusId); }
  function setControls() {
    const pending = currentRecord() && !isConfirmed(currentRecord());
    $("create-booking").disabled = !available || busy || Boolean(pending);
    $("new-session").disabled = busy || session.ids.length === 0;
    $("new-session").title = session.ids.length ? "Restart session counters. Saved bookings and waiting deliveries are kept in history." : "This session is already empty.";
    for (const input of document.querySelectorAll('input[name="scenario"]')) input.disabled = busy || Boolean(pending);
    for (const input of [$("reservation-id"), $("guest-address")]) {
      input.disabled = busy;
      input.readOnly = Boolean(pending);
    }
    $("delivery-channel").disabled = busy || Boolean(pending);
    $("edit-contact").hidden = !currentRecord() || currentRecord().status !== "PENDING" || contactEditing;
    $("edit-contact").disabled = busy || !available;
    $("contact-form").hidden = !contactEditing;
    $("save-contact").disabled = busy || !available || currentRecord()?.status !== "PENDING";
    $("bring-online").disabled = busy || !available;
    const inspection = records.get(inspectId);
    const waitingInspection = inspection && !isConfirmed(inspection);
    $("online-toggle").disabled = busy || !available || !waitingInspection;
    $("drop-ack").disabled = busy || !available || !waitingInspection || Boolean(state?.guest?.dropNextAck);
    if (!available && $("inspect-dialog").open) text("guest-message", "Booking service offline. We’ll reconnect automatically; this delivery is preserved.");
    else if ($("guest-message").textContent.startsWith("Booking service offline.")) text("guest-message", "");
  }
  async function request(path, options = {}) {
    const response = await fetch(path, { ...options, cache: "no-store", signal: AbortSignal.timeout(7000), headers: { Accept: "application/json", ...(options.body ? { "Content-Type": "application/json" } : {}) } });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      const detail = data?.detail;
      const error = new Error(Array.isArray(detail) ? detail.map(item => item.msg).join(" ") : detail || "The service could not complete this request.");
      error.status = response.status; throw error;
    }
    if (!data) throw new Error("The service returned an unreadable response.");
    return data;
  }
  const stateUrl = id => `/demo/state?${new URLSearchParams(id ? { reservationId: id, limit: "1", matchReceipts: "true" } : { limit: "50", offset: String(scope === "history" ? historyOffset : 0), matchReceipts: "true" })}`;
  function merge(next) {
    for (const record of next.bookings || []) records.set(record.reservationId, record);
    for (const receipt of next.guest?.inbox || []) receipts.set(receipt.deliveryId, receipt);
  }
  function nextReference() {
    let highest = 0;
    for (const id of records.keys()) { const match = /^R-DEMO-(\d+)$/.exec(id); if (match) highest = Math.max(highest, Number(match[1])); }
    return `R-DEMO-${String(highest + 1).padStart(3, "0")}`;
  }
  function prepareBooking() {
    focusId = ""; contactEditing = false;
    $("delivery-channel").value = "EMAIL"; setChannel();
    $("reservation-id").value = nextReference();
    $("guest-address").value = "guest@example.test";
    message(); render(); saveSession();
  }
  function selectMode(nextMode) {
    if (!modes[nextMode]) return;
    mode = nextMode;
    if (isConfirmed(currentRecord())) prepareBooking();
    text("scenario-name", modes[mode].title); text("scenario-copy", modes[mode].copy);
    render();
  }
  function renderFocused() {
    const record = currentRecord();
    if (record?.status !== "PENDING") contactEditing = false;
    const receipt = record && receipts.get(record.deliveryId);
    $("guest-receipt").hidden = !receipt;
    $("guest-empty").hidden = Boolean(receipt);
    const completed = isConfirmed(record);
    const steps = [Boolean(record), Boolean(receipt) || completed, completed];
    document.querySelectorAll("#delivery-progress li").forEach((item, index) => {
      item.dataset.state = steps[index] ? "done" : record && steps[index - 1] ? "current" : "pending";
      item.querySelector(".progress-dot").textContent = steps[index] ? "✓" : String(index + 1);
      item.setAttribute("aria-label", `${["Saved", "Delivered", "Confirmed"][index]}: ${steps[index] ? "complete" : item.dataset.state === "current" ? "in progress" : "not yet"}`);
      if (item.dataset.state === "current") item.setAttribute("aria-current", "step"); else item.removeAttribute("aria-current");
    });
    const label = $("create-booking").querySelector("span");
    if (label) label.textContent = record ? completed ? "New booking" : "Delivery in progress…" : modes[mode].action;
    text("booking-title", !record ? "Start with a booking." : completed ? "Booking delivered." : "Following this booking.");
    text("form-hint", !record ? "Creates one demo booking." : completed ? "Prepares the next booking without sending it." : "This booking is saved. Follow its delivery alongside.");
    text("sender-status", !record ? "Ready to send." : completed ? "Delivery confirmed" : !state?.guest?.online ? "Saved. Delivery paused." : receipt ? "Guest received it. Recovering the reply…" : "Saved. Sending confirmation…");
    text("sender-detail", !record ? "Choose a scenario, then send one confirmation." : completed ? session.modes[focusId] === "lost" ? `Recovered in ${record.attempts} attempts. The guest has one copy.` : session.modes[focusId] === "offline" ? "Delivered after reconnection. The guest has one copy." : "The guest has one saved confirmation." : !state?.guest?.online ? "No delivery attempts while the guest is offline." : receipt ? "A retry checks the receipt. It won’t add another guest copy." : "Waiting for the guest to receive it.");
    text("receipt-state", !record ? "Not sent yet" : completed ? "Delivered and confirmed" : receipt ? "Received · awaiting reply" : "Not delivered yet");
    $("receipt-state").dataset.state = receipt ? "received" : "waiting";
    text("empty-copy", record ? state?.guest?.online ? "Your booking is saved. Waiting for its current contact to be confirmed." : "Your booking is safely saved. Reconnect the guest to continue." : "Your guest’s confirmation appears here after delivery.");
    $("next-action").hidden = !record || completed || Boolean(state?.guest?.online);
    text("next-action-title", "Ready to bring the guest back?");
    text("next-action-copy", "Reconnect them to deliver this saved booking. No new reservation is created.");
    $("receipt-code-wrap").hidden = !receipt;
    if (receipt) {
      text("receipt-reservation", receipt.reservationId); text("receipt-guest", `${receipt.channel === "SMS" ? "SMS · " : ""}${receipt.guest}`);
      text("receipt-confirmation-code", receipt.confirmationCode);
      text("receipt-intro", "One confirmation, safely saved for your stay.");
    }
    if (record && completed && notifyIds.has(focusId) && !announced.has(record.deliveryId)) {
      announced.add(record.deliveryId); notifyIds.delete(focusId);
      message();
      showToast("Confirmation delivered", `${record.reservationId} reached the guest. One copy saved.`);
    }
  }
  function renderActivity() {
    const ids = scope === "session" ? [...session.ids].reverse() : (state?.bookings || []).map(record => record.reservationId);
    const list = ids.map(id => records.get(id)).filter(Boolean);
    const confirmed = session.ids.filter(id => isConfirmed(records.get(id))).length;
    text("session-created", session.ids.length); text("session-confirmed", confirmed); text("session-pending", session.ids.length - confirmed);
    text("scope-history-count", state?.totals?.bookings ?? "—");
    $("scope-session").setAttribute("aria-pressed", String(scope === "session"));
    $("scope-history").setAttribute("aria-pressed", String(scope === "history"));
    const signature = JSON.stringify([scope, list.map(record => [record.reservationId, record.guest, record.status, record.attempts, copies(record), receipts.get(record.deliveryId)?.confirmationCode])]);
    if (signature !== lastActivitySignature) {
      lastActivitySignature = signature;
      $("activity-rows").replaceChildren();
      for (const record of list) {
        const row = document.createElement("tr"); row.dataset.reservation = record.reservationId; row.dataset.status = record.status;
        const values = [record.reservationId, record.guest, status(record), record.attempts ?? "—", copies(record)];
        values.forEach((value, index) => { const cell = document.createElement("td"); cell.dataset.label = ["Booking", "Guest", "Delivery", "Attempts", "Guest copies"][index]; cell.textContent = String(value); if (index === 2) cell.className = isConfirmed(record) ? "delivery-confirmed" : "delivery-waiting"; row.append(cell); });
        const codeCell = document.createElement("td"); codeCell.dataset.label = "Confirmation code";
        const receipt = receipts.get(record.deliveryId);
        if (receipt) {
          const code = document.createElement("button"); code.type = "button"; code.className = "activity-code";
          code.textContent = receipt.confirmationCode + " ⧉"; code.setAttribute("aria-label", `Copy confirmation code ${receipt.confirmationCode}`);
          code.addEventListener("click", () => copyCode(receipt.confirmationCode)); codeCell.append(code);
        } else if (isConfirmed(record)) {
          const reveal = document.createElement("button"); reveal.type = "button"; reveal.className = "activity-code"; reveal.textContent = "Show code";
          reveal.addEventListener("click", () => action(async () => { merge(await request(stateUrl(record.reservationId))); render(); })); codeCell.append(reveal);
        } else codeCell.textContent = "Not received yet";
        row.append(codeCell);
        const cell = document.createElement("td"); cell.dataset.label = "Details";
        const button = document.createElement("button"); button.type = "button"; button.className = "review-button"; button.textContent = "Review ↗"; button.setAttribute("aria-label", `Review ${record.reservationId}`); button.addEventListener("click", () => openInspection(record.reservationId)); cell.append(button); row.append(cell); $("activity-rows").append(row);
      }
    }
    $("activity-empty").hidden = list.length > 0;
    document.querySelector(".activity-table-wrap").hidden = list.length === 0;
    text("activity-summary", scope === "session" ? "Saved bookings keep one guest copy, even after retries." : list.length ? `Showing ${historyOffset + 1}–${historyOffset + list.length} of ${state.totals.bookings} saved bookings.` : "No saved bookings yet.");
    $("history-prev").hidden = scope !== "history" || historyOffset === 0;
    $("history-next").hidden = scope !== "history" || !state?.pagination?.nextOffset;
  }
  function renderInspection() {
    const record = records.get(inspectId); if (!record) return;
    const receipt = receipts.get(record.deliveryId);
    $("inspect-confirmation-code").hidden = !receipt; $("inspect-code-empty").hidden = Boolean(receipt);
    if (receipt) text("inspect-confirmation-code", receipt.confirmationCode + " ⧉");
    text("inspect-title", record.reservationId); text("inspect-guest", record.guest);
    text("inspect-status", status(record)); text("inspect-attempts", record.attempts ?? "—"); text("inspect-copies", copies(record));
    text("inspect-saved", when(record.createdAt)); text("inspect-received", receipt ? when(receipt.receivedAt) : copies(record) ? "Saved in the guest inbox" : "Waiting"); text("inspect-confirmed", when(record.acknowledgedAt));
    for (const [id, done] of [["inspect-saved", Boolean(record.createdAt)], ["inspect-received", copies(record) > 0], ["inspect-confirmed", isConfirmed(record)]]) $(id).closest("li").dataset.state = done ? "complete" : "waiting";
    text("inspect-delivery-id", record.deliveryId); text("inspect-retry", isConfirmed(record) ? "Complete · no more retries" : !state?.guest?.online ? "Paused until the guest reconnects" : `Next retry: ${when(record.nextAttemptAt)}`);
  }
  function render() {
    renderFocused(); renderActivity(); renderInspection(); setControls();
    if ($("lookup-dialog").open) renderLookupRecent();
    const online = Boolean(state?.guest?.online);
    $("online-toggle").setAttribute("aria-checked", String(online));
    $("online-toggle").setAttribute("aria-label", `Guest connection ${online ? "online" : "offline"}`);
    $("drop-ack").setAttribute("aria-pressed", String(Boolean(state?.guest?.dropNextAck)));
    text("drop-ack", state?.guest?.dropNextAck ? "Next reply will be lost" : "Lose next delivery reply");
    $("guest-light").dataset.online = String(online);
    text("metric-guest", online ? "Guest online" : "Guest offline");
    text("online-help", online ? "Waiting deliveries can proceed." : "Waiting deliveries are safely paused.");
  }
  async function refresh() {
    if (busy || document.hidden) return;
    try {
      const next = await request(stateUrl());
      state = next; merge(next);
      for (const id of new Set([focusId, inspectId].filter(Boolean))) {
        const record = records.get(id);
        if (!(next.bookings || []).some(item => item.reservationId === id) || (record && !receipts.has(record.deliveryId))) merge(await request(stateUrl(id)));
      }
      available = true; delay = 1000;
      if (firstRead) { firstRead = false; if (!focusId && !referenceEdited) $("reservation-id").value = nextReference(); else if (records.has(focusId)) { $("reservation-id").value = focusId; $("guest-address").value = records.get(focusId).guest; } }
      $("service-alert").hidden = true; text("system-state", "Connected"); $("system-state").dataset.state = "ready";
      if (previousOutage) showToast("Connection restored", "Your saved bookings and draft are still here.");
      previousOutage = false;
      render(); saveSession(); text("updated-at", `Updated ${new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", second: "2-digit" }).format(new Date())}`);
    } catch {
      available = false; previousOutage = true; delay = Math.min(15000, delay * 2);
      $("service-alert").hidden = false; text("system-state", "Service offline · reconnecting"); $("system-state").dataset.state = "error"; setControls();
    }
  }
  async function serialRefresh() {
    if (refreshing) return refreshing;
    refreshing = refresh().finally(() => { refreshing = null; }); return refreshing;
  }
  async function action(work) {
    if (busy) return;
    if (refreshing) await refreshing;
    if (busy) return;
    busy = true; setControls();
    try { await work(); } catch (error) {
      const detail = error.message || "This action could not be completed.";
      if ($("inspect-dialog").open) { text("guest-message", detail); $("guest-message").dataset.kind = "error"; }
      else message(detail, true);
    }
    finally { busy = false; render(); saveSession(); }
  }
  async function sendBooking() {
    if (currentRecord() && !isConfirmed(currentRecord())) return;
    if (isConfirmed(currentRecord())) { prepareBooking(); setTimeout(() => $("reservation-id").focus(), 0); return; }
    if (!available || !$("booking-form").reportValidity()) return;
    const payload = { reservationId: $("reservation-id").value.trim(), guest: $("guest-address").value.trim().toLowerCase(), channel: $("delivery-channel").value };
    message("Saving your booking…");
    await request("/demo/guest", { method: "PATCH", body: JSON.stringify({ online: mode !== "offline", dropNextAck: mode === "lost" }) });
    let result;
    try { result = await request("/bookings", { method: "POST", body: JSON.stringify(payload) }); }
    catch (error) {
      if (error.status) throw error;
      const check = await request(stateUrl(payload.reservationId));
      result = check.bookings?.find(record => record.guest === payload.guest && (record.channel || "EMAIL") === payload.channel);
      if (!result) throw new Error("The booking was not found after the connection failed. Your reference is kept; you can send it again.");
    }
    focusId = payload.reservationId;
    if (!session.ids.includes(focusId)) session.ids.push(focusId);
    session.modes[focusId] = mode; notifyIds.add(focusId);
    records.set(focusId, { ...payload, ...result });
    const next = await request(stateUrl(focusId)); merge(next);
    historyOffset = 0; scope = "session";
    state = { ...state, totals: next.totals, bookings: [...next.bookings, ...(state?.bookings || []).filter(record => record.reservationId !== focusId)].slice(0, 50), guest: { ...state?.guest, ...next.guest } };
    message(); render(); saveSession();
    if (mode === "offline") setTimeout(() => $("bring-online").focus(), 0);
  }
  async function openInspection(id) {
    await action(async () => {
      inspectId = id; merge(await request(stateUrl(id))); renderInspection();
      if (!$("inspect-dialog").open) $("inspect-dialog").showModal();
    });
  }
  async function copyCode(code) {
    $("confirmation-code").value = code;
    try { await navigator.clipboard.writeText(code); showToast("Code copied", `${code} is ready to paste into Find a booking.`); }
    catch { showToast("Confirmation code", `${code} — also available in Delivery activity and the finder.`); }
  }
  function renderLookupRecent() {
    const recent = [...receipts.values()].sort((a, b) => String(b.receivedAt).localeCompare(String(a.receivedAt))).slice(0, 5);
    const signature = JSON.stringify(recent.map(item => item.confirmationCode));
    if ($("lookup-recent").dataset.signature === signature) return;
    $("lookup-recent").dataset.signature = signature;
    $("lookup-recent").replaceChildren();
    if (!recent.length) return;
    const heading = document.createElement("h3"); heading.textContent = "Recent confirmations";
    const choices = document.createElement("div"); choices.className = "lookup-codes";
    for (const receipt of recent) {
      const button = document.createElement("button"); button.type = "button"; button.className = "lookup-recent-code";
      const code = document.createElement("strong"); code.textContent = receipt.confirmationCode;
      const ref = document.createElement("span"); ref.textContent = receipt.reservationId;
      button.append(code, ref); button.addEventListener("click", () => lookup(receipt.confirmationCode)); choices.append(button);
    }
    $("lookup-recent").append(heading, choices);
  }
  async function lookup(code) {
    if (!code.trim()) return;
    text("lookup-result", "Finding your booking…");
    $("lookup-result").dataset.kind = "info";
    await action(async () => {
      try {
        const found = await request(`/${encodeURIComponent(code.trim())}`);
        const detail = await request(stateUrl(found.reservationId));
        const record = detail.bookings?.find(item => item.reservationId === found.reservationId);
        if (!record) throw new Error("The booking could not be loaded. Please try again.");
        merge(detail); focusId = record.reservationId;
        state = { ...state, guest: { ...state?.guest, online: detail.guest.online, dropNextAck: detail.guest.dropNextAck } };
        $("reservation-id").value = record.reservationId; $("guest-address").value = record.guest; $("delivery-channel").value = record.channel || "EMAIL"; setChannel(false);
        if ($("lookup-dialog").open) $("lookup-dialog").close();
        text("lookup-result", ""); message(); render(); saveSession();
        showToast("Booking found", `${record.reservationId} is shown on the booking desk.`);
        setTimeout(() => {
          const target = receipts.has(record.deliveryId) ? $("receipt-code") : $("bring-online").hidden ? $("reservation-id") : $("bring-online");
          target.focus();
        }, 0);
      } catch (error) {
        text("lookup-result", error.status === 404 ? "No booking found for that code. Choose a recent confirmation or check the five-character code." : error.message);
        $("lookup-result").dataset.kind = "error";
      }
    });
  }
  function editDraft(field) {
    if (field === "reservation-id") referenceEdited = true;
    const record = currentRecord();
    if (!record || !isConfirmed(record) || busy) return;
    if (field === "guest-address") $("reservation-id").value = nextReference();
    focusId = ""; message(); render(); saveSession();
  }
  $("reservation-id").addEventListener("input", () => editDraft("reservation-id"));
  $("guest-address").addEventListener("input", () => editDraft("guest-address"));
  function setChannel(useSample = true) {
    const sms = $("delivery-channel").value === "SMS";
    const field = $("guest-address");
    field.type = sms ? "tel" : "email";
    field.placeholder = sms ? "+15555550123" : "guest@example.test";
    text("guest-address-label", sms ? "Guest phone" : "Guest email");
    text("guest-help", sms ? "Synthetic international phone, for example +15555550123. No real SMS." : "A sample guest address for this demo.");
    if (useSample && ["guest@example.test", "+15555550123"].includes(field.value)) field.value = sms ? "+15555550123" : "guest@example.test";
  }
  $("delivery-channel").addEventListener("change", () => {
    const selected = $("delivery-channel").value;
    if (isConfirmed(currentRecord())) { prepareBooking(); $("delivery-channel").value = selected; }
    setChannel();
  });
  $("edit-contact").addEventListener("click", () => {
    const record = currentRecord(); if (!record || record.status !== "PENDING") return;
    contactEditing = true; contactVersion = record.contactVersion || 1;
    $("contact-channel").value = record.channel || "EMAIL";
    $("contact-address").value = record.guest;
    text("contact-message", ""); setControls(); $("contact-address").focus();
  });
  $("cancel-contact").addEventListener("click", () => { contactEditing = false; setControls(); });
  $("contact-form").addEventListener("submit", event => {
    event.preventDefault(); const record = currentRecord(); if (!record || record.status !== "PENDING") return;
    action(async () => {
      try {
        await request(`/bookings/${encodeURIComponent(record.reservationId)}/contact`, { method:"PATCH", body:JSON.stringify({guest:$("contact-address").value.trim(),channel:$("contact-channel").value,expectedVersion:contactVersion}) });
        merge(await request(stateUrl(record.reservationId))); contactEditing = false;
        const latest = currentRecord(); $("guest-address").value = latest.guest; $("delivery-channel").value = latest.channel; setChannel(false);
        showToast("Contact updated", "Only the new destination can receive this confirmation."); render(); saveSession();
      } catch (error) {
        text("contact-message", error.status === 409 ? "This contact was updated or already confirmed. Refresh the booking before trying again." : error.message);
        if (error.status === 409) { merge(await request(stateUrl(record.reservationId))); render(); }
      }
    });
  });
  $("booking-form").addEventListener("submit", event => { event.preventDefault(); action(sendBooking); });
  for (const input of document.querySelectorAll('input[name="scenario"]')) input.addEventListener("change", () => selectMode(input.value));
  $("bring-online").addEventListener("click", () => action(async () => {
    const guest = await request("/demo/guest", { method: "PATCH", body: JSON.stringify({ online: true }) });
    state.guest = { ...state.guest, ...guest }; render();
  }));
  $("new-session").addEventListener("click", () => {
    if (busy) return;
    session = freshSession(); mode = "normal"; $("mode-normal").checked = true; scope = "session"; historyOffset = 0;
    notifyIds.clear(); prepareBooking(); selectMode("normal"); saveSession();
    showToast("New session ready", "Counters are back to zero. Saved bookings and waiting deliveries remain in history.");
  });
  for (const name of ["session", "history"]) $("scope-" + name).addEventListener("click", () => { scope = name; historyOffset = 0; renderActivity(); serialRefresh(); });
  $("history-prev").addEventListener("click", () => { historyOffset = Math.max(0, historyOffset - 50); serialRefresh(); });
  $("history-next").addEventListener("click", () => { if (state?.pagination?.nextOffset) { historyOffset = state.pagination.nextOffset; serialRefresh(); } });
  $("open-lookup").addEventListener("click", () => { text("lookup-result", ""); renderLookupRecent(); $("lookup-dialog").showModal(); });
  $("lookup-close").addEventListener("click", () => $("lookup-dialog").close());
  $("lookup-form").addEventListener("submit", event => { event.preventDefault(); if ($("lookup-form").reportValidity()) lookup($("confirmation-code").value); });
  $("receipt-code").addEventListener("click", () => copyCode($("receipt-confirmation-code").textContent));
  $("inspect-confirmation-code").addEventListener("click", () => { const receipt = receipts.get(records.get(inspectId)?.deliveryId); if (receipt) copyCode(receipt.confirmationCode); });
  $("inspect-close").addEventListener("click", () => $("inspect-dialog").close());
  $("show-on-desk").addEventListener("click", () => {
    focusId = inspectId; const record = currentRecord();
    $("reservation-id").value = record.reservationId; $("guest-address").value = record.guest; $("delivery-channel").value = record.channel || "EMAIL"; setChannel(false);
    $("inspect-dialog").close(); render(); saveSession(); $("create-booking").focus();
  });
  $("online-toggle").addEventListener("click", () => action(async () => {
    const guest = await request("/demo/guest", { method: "PATCH", body: JSON.stringify({ online: !state.guest.online }) }); state.guest = { ...state.guest, ...guest }; render();
  }));
  $("drop-ack").addEventListener("click", () => action(async () => {
    const guest = await request("/demo/guest", { method: "PATCH", body: JSON.stringify({ dropNextAck: true }) }); state.guest = { ...state.guest, ...guest }; render();
  }));
  $("toast-close").addEventListener("click", () => { clearTimeout(toastTimer); $("toast").hidden = true; });
  for (const name of ["mouseenter", "focusin"]) $("toast").addEventListener(name, () => clearTimeout(toastTimer));
  for (const name of ["mouseleave", "focusout"]) $("toast").addEventListener(name, () => { toastTimer = setTimeout(() => { $("toast").hidden = true; }, 6000); });
  for (const dialog of [$("lookup-dialog"), $("inspect-dialog")]) dialog.addEventListener("click", event => { if (event.target === dialog) { const rect = dialog.getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close(); } });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) serialRefresh(); });
  async function poll() { if (!document.hidden && !busy) await serialRefresh(); setTimeout(poll, delay); }
  mode = modes[session.modes[focusId]] ? session.modes[focusId] : "normal";
  $("mode-" + mode).checked = true;
  text("scenario-name", modes[mode].title); text("scenario-copy", modes[mode].copy);
  render(); serialRefresh().finally(() => setTimeout(poll, delay));
})();
