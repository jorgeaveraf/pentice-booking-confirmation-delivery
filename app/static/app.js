"use strict";

(() => {
  const el = {
    system: document.getElementById("system-state"),
    serviceAlert: document.getElementById("service-alert"),
    serviceAlertCopy: document.getElementById("service-alert-copy"),
    guestEmpty: document.getElementById("guest-empty"),
    guestReceipt: document.getElementById("guest-receipt"),
    emptyCopy: document.getElementById("empty-copy"),
    resetView: document.getElementById("reset-demo-view"),
    form: document.getElementById("booking-form"),
    reservation: document.getElementById("reservation-id"),
    guestAddress: document.getElementById("guest-address"),
    create: document.getElementById("create-booking"),
    bookingMessage: document.getElementById("booking-message"),
    senderStatus: document.getElementById("sender-status"),
    senderDetail: document.getElementById("sender-detail"),
    receiptState: document.getElementById("receipt-state"),
    receiptIntro: document.getElementById("receipt-intro"),
    receiptReservation: document.getElementById("receipt-reservation"),
    receiptGuest: document.getElementById("receipt-guest"),
    receiptCodeWrap: document.getElementById("receipt-code-wrap"),
    receiptCode: document.getElementById("receipt-code"),
    codeValue: document.getElementById("confirmation-code"),
    receiptCodeValue: document.getElementById("receipt-confirmation-code"),
    lookupForm: document.getElementById("lookup-form"),
    receiptFoot: document.getElementById("receipt-foot"),
    nextAction: document.getElementById("next-action"),
    nextTitle: document.getElementById("next-action-title"),
    nextCopy: document.getElementById("next-action-copy"),
    bringOnline: document.getElementById("bring-online"),
    lookupResult: document.getElementById("lookup-result"),
    guestStatus: document.getElementById("metric-guest"),
    onlineHelp: document.getElementById("online-help"),
    guestLight: document.getElementById("guest-light"),
    onlineToggle: document.getElementById("online-toggle"),
    dropAck: document.getElementById("drop-ack"),
    guestMessage: document.getElementById("guest-message"),
    scenarioHint: document.getElementById("scenario-hint"),
    lostReceipt: document.getElementById("try-lost-receipt"),
    offline: document.getElementById("guest-offline"),
    loseOne: document.getElementById("lose-one-receipt"),
    rows: document.getElementById("booking-rows"),
    updatedAt: document.getElementById("updated-at"),
    recentList: document.getElementById("recent-list"),
    recentCount: document.getElementById("recent-count"),
    inboxList: document.getElementById("inbox-list")
  };

  let state = null;
  let focusId = "";
  let focusedBooking = null;
  let actionCount = 0;
  let pollInFlight = false;
  let pollPromise = null;
  let pollTimer = null;
  let lastError = "";
  let lastBookingSignature = "";
  let lastInboxSignature = "";
  let lastFocusedSignature = "";
  let lastGuestSignature = "";
  let queue = Promise.resolve();
  let scenario = "";
  let backendAvailable = false;
  let pollDelay = 1000;
  let suggestedIdPrepared = false;
  let reservationEdited = false;

  function text(node, value) {
    if (node && node.textContent !== String(value ?? "")) node.textContent = String(value ?? "");
  }

  function message(node, value, kind = "") {
    text(node, value);
    if (!node) return;
    if (kind) node.dataset.kind = kind;
    else delete node.dataset.kind;
  }

  function asArray(value) { return Array.isArray(value) ? value : []; }
  function asText(value, fallback = "—") { return value === undefined || value === null || value === "" ? fallback : String(value); }
  function acked(record) { return String(record?.status || "").toUpperCase() === "ACKED"; }
  function dateText(value) {
    if (!value) return "—";
    const date = new Date(typeof value === "number" ? value * 1000 : value);
    return Number.isNaN(date.getTime()) ? String(value) : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
  }
  function countText(value) { return Number.isFinite(Number(value)) ? String(Number(value)) : "0"; }
  function makeCell(value, label, className = "") {
    const cell = document.createElement("td");
    cell.textContent = value;
    cell.dataset.label = label;
    if (className) cell.className = className;
    return cell;
  }
  function setSystem(value, kind = "") {
    text(el.system, value);
    if (kind) el.system.dataset.state = kind;
    else delete el.system.dataset.state;
  }
  function setBusy(busy) {
    const unavailable = !backendAvailable;
    el.create.disabled = busy || unavailable;
    el.resetView.disabled = busy;
    el.onlineToggle.disabled = busy || unavailable || !state?.guest;
    el.dropAck.disabled = busy || unavailable || !state?.guest || Boolean(state?.guest?.dropNextAck);
    el.lostReceipt.disabled = busy || unavailable;
    el.offline.disabled = busy || unavailable;
    el.loseOne.disabled = busy || unavailable;
    el.bringOnline.disabled = busy || unavailable;
  }
  function enqueue(task) {
    actionCount += 1;
    setBusy(true);
    const run = async () => {
      if (pollPromise) await pollPromise;
      return task();
    };
    const next = queue.then(run, run);
    queue = next.catch(() => undefined);
    return next.finally(() => {
      actionCount = Math.max(0, actionCount - 1);
      setBusy(actionCount > 0);
    });
  }

  async function json(response) {
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      const detail = data && (data.detail || data.message);
      const explanation = Array.isArray(detail) ? detail.map(item => item.msg || "Check the booking details.").join(" ") : detail;
      throw new Error(explanation ? String(explanation) : `Request failed (${response.status})`);
    }
    if (!data || typeof data !== "object") throw new Error("The server returned an unexpected response.");
    return data;
  }
  async function request(path, options = {}) {
    return json(await fetch(path, {
      ...options,
      signal: AbortSignal.timeout(5000),
      headers: { Accept: "application/json", ...(options.body ? { "Content-Type": "application/json" } : {}), ...options.headers },
      cache: "no-store"
    }));
  }
  function stateUrl(reservationId = "") {
    const query = new URLSearchParams({ limit: "50" });
    if (reservationId) query.set("reservationId", reservationId);
    return `/demo/state?${query.toString()}`;
  }

  function renderGuest(guest) {
    const online = Boolean(guest?.online);
    const drop = Boolean(guest?.dropNextAck);
    const snapshot = JSON.stringify({ online, drop });
    if (snapshot !== lastGuestSignature) {
      text(el.guestStatus, online ? "Guest is online" : "Guest is offline");
      text(el.onlineHelp, online ? "Available to receive the confirmation." : "A new confirmation will wait until they come back.");
      el.guestLight.dataset.online = String(online);
      el.onlineToggle.setAttribute("aria-checked", String(online));
      el.onlineToggle.setAttribute("aria-label", `Guest is ${online ? "online" : "offline"}. Activate to turn ${online ? "offline" : "online"}.`);
      el.dropAck.setAttribute("aria-pressed", String(drop));
      text(el.dropAck, drop ? "Next reply will be lost" : "Lose the next reply");
      lastGuestSignature = snapshot;
    }
    setBusy(actionCount > 0);
  }

  function renderFocused(record, inbox) {
    const snapshot = JSON.stringify([record, inbox.map(item => [item.confirmationCode, item.reservationId, item.receivedAt]), state?.guest?.online, state?.guest?.dropNextAck]);
    if (snapshot === lastFocusedSignature) return;
    lastFocusedSignature = snapshot;
    const reservation = record?.reservationId || focusId || el.reservation.value.trim() || "R-DEMO-001";
    text(el.receiptReservation, reservation);
    text(el.receiptGuest, record?.guest || el.guestAddress.value.trim() || "guest@example.test");
    const envelope = record ? inbox.find(item => item.reservationId === reservation) : null;
    const receivedCopy = Boolean(envelope);
    el.guestReceipt.hidden = !receivedCopy;
    el.guestEmpty.hidden = receivedCopy;
    el.resetView.hidden = !record;
    const complete = acked(record);
    const states = [Boolean(record), receivedCopy || complete, complete];
    document.querySelectorAll("#delivery-progress li").forEach((item, index) => {
      item.dataset.state = states[index] ? "done" : record && states[index - 1] ? "current" : "pending";
      item.querySelector(".progress-dot").textContent = states[index] ? "✓" : String(index + 1);
      item.setAttribute("aria-label", `${["Saved", "Delivered", "Confirmed"][index]}: ${states[index] ? "complete" : item.dataset.state === "current" ? "in progress" : "not yet"}`);
      if (item.dataset.state === "current") item.setAttribute("aria-current", "step");
      else item.removeAttribute("aria-current");
    });
    if (record) {
      el.bringOnline.hidden = false;
      const received = inbox.some(item => item.reservationId === reservation);
      text(el.senderStatus, acked(record) ? "Confirmed" : !state?.guest?.online ? "Saved. Delivery paused." : received ? "Guest received it · waiting for reply" : "Waiting for guest receipt");
      if (acked(record) && el.bookingMessage.dataset.kind !== 'error') {
        message(el.bookingMessage, `${record.reservationId} reached the guest. You can create the next booking.`, 'success');
        text(el.create.querySelector('span'), 'Send another confirmation');
      }
      text(el.senderDetail, acked(record) ? "The confirmation is saved in the guest’s inbox." : !state?.guest?.online ? "Saved. Waiting for the guest to reconnect." : received ? "Guest copy is saved. Waiting for the acknowledgement." : "Saved. Waiting for the guest’s receipt.");
      text(el.receiptState, acked(record) ? "Confirmed" : received ? "Guest received it" : !state?.guest?.online ? "Not delivered yet" : "Waiting for guest");
      el.receiptState.dataset.state = received || acked(record) ? "received" : "waiting";
      text(el.receiptIntro, received ? "The guest has this confirmation in their inbox." : !state?.guest?.online ? "Saved. Waiting for the guest to reconnect." : "This copy appears when the guest receives the booking.");
      el.receiptCodeWrap.hidden = !envelope;
      if (envelope) text(el.receiptCodeValue, envelope.confirmationCode || "—");
      text(el.receiptFoot, envelope ? "Select the code to look up this booking." : "The confirmation code appears here when the guest receives it.");
      if (!receivedCopy) text(el.emptyCopy, !state?.guest?.online ? "Your booking is saved. Reconnect the guest below to deliver their confirmation." : "Your booking is saved. Waiting for the guest to receive their confirmation.");
      if (!acked(record) && !state?.guest?.online) {
        el.nextAction.hidden = false;
        text(el.nextTitle, "The guest is offline. Let’s reconnect them.");
        text(el.nextCopy, "Your booking is safe. No delivery attempts are wasted while they’re away.");
      } else if (!acked(record) && state?.guest?.dropNextAck) {
        el.nextAction.hidden = false;
        text(el.nextTitle, received ? "Guest received it · reply was lost." : "The next reply will be lost.");
        text(el.nextCopy, "The sender will retry; the guest inbox keeps one copy.");
        el.bringOnline.hidden = true;
      } else {
        el.nextAction.hidden = true;
        el.bringOnline.hidden = false;
      }
      renderRecordTable(record);
    } else {
      text(el.senderStatus, "Ready when you are.");
      text(el.senderDetail, "Start with “Send confirmation” above.");
      text(el.receiptState, "Not sent yet");
      text(el.emptyCopy, "Send the sample booking to see your guest’s confirmation here.");
      text(el.create.querySelector("span"), "Send confirmation");
      delete el.receiptState.dataset.state;
      text(el.receiptIntro, "When the guest receives it, their confirmation will appear here.");
      el.receiptCodeWrap.hidden = true;
      text(el.receiptFoot, "The code appears only after this confirmation is saved for the guest.");
      el.nextAction.hidden = true;
      renderRecordTable(null);
    }
  }

  function renderRecordTable(record) {
    const signature = JSON.stringify(record);
    if (signature === lastBookingSignature) return;
    lastBookingSignature = signature;
    el.rows.replaceChildren();
    if (!record) {
      const row = document.createElement("tr");
      row.className = "empty-row";
      const cell = document.createElement("td");
      cell.colSpan = 5;
      cell.textContent = "Create a booking to see its delivery record.";
      row.append(cell);
      el.rows.append(row);
      return;
    }
    const row = document.createElement("tr");
    row.append(makeCell(asText(record.reservationId), "Reservation", "mono"), makeCell(asText(record.guest), "Guest"));
    const status = document.createElement("td");
    status.dataset.label = "Status";
    const pill = document.createElement("span");
    pill.className = "status-pill";
    pill.dataset.status = acked(record) ? "acked" : "pending";
    pill.textContent = asText(record.status, "UNKNOWN");
    status.append(pill);
    row.append(status, makeCell(countText(record.attempts), "Attempts"), makeCell(state?.delivery?.paused ? "On reconnection" : dateText(record.nextAttemptAt), "Next retry"));
    el.rows.append(row);
  }

  function renderRecent(bookings, total) {
    const signature = JSON.stringify(bookings.map(b => [b.reservationId, b.status, b.guest]));
    if (signature === el.recentList.dataset.signature) return;
    el.recentList.dataset.signature = signature;
    el.recentList.replaceChildren();
    text(el.recentCount, `${countText(total)} total`);
    if (!bookings.length) {
      const item = document.createElement("li");
      item.textContent = "No bookings to show yet.";
      el.recentList.append(item);
      return;
    }
    for (const booking of bookings.slice(0, 10)) {
      const item = document.createElement("li");
      const name = document.createElement("button");
      name.type = "button";
      name.textContent = asText(booking.reservationId);
      name.addEventListener("click", () => enqueue(async () => {
        focusId = booking.reservationId;
        focusedBooking = booking;
        lastFocusedSignature = "";
        await readState(true);
        document.querySelector(".booking-workspace").scrollIntoView({ block: "start" });
      }));
      const stateLabel = document.createElement("span");
      stateLabel.textContent = `${asText(booking.status, "UNKNOWN")} · ${asText(booking.guest)}`;
      item.append(name, stateLabel);
      el.recentList.append(item);
    }
  }

  function renderInbox(inbox, total) {
    const signature = JSON.stringify(inbox.map(item => [item.confirmationCode, item.reservationId, item.guest, item.receivedAt]));
    if (signature === lastInboxSignature) return;
    lastInboxSignature = signature;
    el.inboxList.replaceChildren();
    if (!inbox.length) {
      const empty = document.createElement("li");
      empty.className = "empty-state";
      empty.textContent = total ? `${countText(total)} receipts are in the guest inbox; recent copies will appear here.` : "No confirmations received yet.";
      el.inboxList.append(empty);
      return;
    }
    for (const envelope of inbox) {
      const entry = document.createElement("li");
      entry.className = "inbox-item";
      const main = document.createElement("div");
      main.className = "inbox-item-main";
      const title = document.createElement("strong");
      title.textContent = asText(envelope.reservationId);
      const guest = document.createElement("span");
      guest.textContent = asText(envelope.guest);
      main.append(title, guest);
      const code = document.createElement("button");
      code.type = "button";
      code.className = "inbox-code mono";
      code.textContent = asText(envelope.confirmationCode);
      code.setAttribute("aria-label", `Look up confirmation ${asText(envelope.confirmationCode)}`);
      code.addEventListener("click", () => lookup(envelope.confirmationCode));
      const time = document.createElement("span");
      time.className = "inbox-time";
      time.textContent = `Received ${dateText(envelope.receivedAt)} · delivery ${asText(envelope.deliveryId)}`;
      entry.append(main, code, time);
      el.inboxList.append(entry);
    }
  }

  function render(next) {
    state = next;
    backendAvailable = true;
    pollDelay = 1000;
    const bookings = asArray(next.bookings);
    const guest = next.guest || {};
    const inbox = asArray(guest.inbox);
    const totals = next.totals || {};
    focusedBooking = bookings.find(item => item.reservationId === focusId) || (focusId && focusedBooking?.reservationId === focusId ? focusedBooking : null);
    if (!suggestedIdPrepared && !reservationEdited && bookings.some(item => item.reservationId === el.reservation.value.trim())) {
      const ids = bookings.map(item => /^R-DEMO-(\d+)$/i.exec(String(item.reservationId || ""))).filter(Boolean).map(match => Number(match[1]));
      if (ids.length) el.reservation.value = `R-DEMO-${String(Math.max(...ids) + 1).padStart(3, "0")}`;
    }
    suggestedIdPrepared = true;
    const bookingSig = JSON.stringify(bookings.map(item => [item.reservationId, item.status, item.guest]));
    renderRecent(bookings, totals.bookings ?? bookings.length);
    renderInbox(inbox, totals.inbox ?? inbox.length);
    renderGuest(guest);
    renderFocused(focusedBooking, inbox);
    const updated = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", second: "2-digit" }).format(new Date());
    text(el.updatedAt, `Updated ${updated}`);
    setSystem("Connected", "ready");
    el.serviceAlert.hidden = true;
    if (el.guestMessage.textContent.startsWith("Connecting to")) text(el.guestMessage, "");
    return bookingSig;
  }

  async function readState(focused = false) {
    const path = stateUrl(focused ? focusId : "");
    const next = await request(path);
    if (!Array.isArray(next.bookings) || !next.guest) throw new Error("The server state is missing booking or guest data.");
    if (focused) {
      const found = next.bookings.find(item => item.reservationId === focusId);
      if (found) {
        const inbox = asArray(next.guest.inbox);
        const snapshot = JSON.stringify([found, inbox.map(item => [item.confirmationCode, item.reservationId, item.receivedAt]), state?.guest?.online, state?.guest?.dropNextAck]);
        focusedBooking = found;
        if (snapshot !== lastFocusedSignature) renderFocused(found, inbox);
      }
      return next;
    }
    render(next);
    return next;
  }

  async function refresh(focused = false) {
    if (document.hidden || pollInFlight || actionCount > 0) return;
    pollInFlight = true;
    try {
      const next = await readState(focused);
      if (!focused && focusId) {
        // The bounded global list can age out the open booking; keep it fresh by ID.
        const focusedState = await request(stateUrl(focusId));
        const target = asArray(focusedState.bookings).find(item => item.reservationId === focusId);
        if (target) {
          focusedBooking = target;
          renderFocused(target, asArray(focusedState.guest?.inbox));
        }
      }
      if (lastError) message(el.guestMessage, "Connection restored. Showing the latest delivery state.", "success");
      lastError = "";
    } catch (error) {
      const detail = error instanceof Error ? error.message : "Could not refresh the demo state.";
      backendAvailable = false;
      setBusy(actionCount > 0);
      if (!lastError) message(el.guestMessage, "Service unavailable. Your saved booking and draft are kept here.", "error");
      lastError = detail;
      setSystem("Service offline · reconnecting", "error");
      el.serviceAlert.hidden = false;
      el.serviceAlertCopy.textContent = state ? "Your draft and last saved delivery are still here. We’ll reconnect automatically." : "Your draft is still here. We’ll reconnect automatically; sending will be available again when the service returns.";
      pollDelay = Math.min(15000, Math.max(1000, pollDelay * 2));
    } finally {
      pollInFlight = false;
    }
  }

  function nextReservation(current) {
    const match = /^R-DEMO-(\d+)$/i.exec(current.trim());
    const next = match ? Number(match[1]) + 1 : 2;
    return `R-DEMO-${String(next).padStart(3, "0")}`;
  }

  async function setGuest(patch) {
    return request("/demo/guest", { method: "PATCH", body: JSON.stringify(patch) });
  }

  async function createBooking({ offline = false, loseAck = false, normal = false, scenarioCopy = "" } = {}) {
    if (!backendAvailable) {
      message(el.bookingMessage, "Sender connection unavailable. The booking was not created.", "error");
      return;
    }
    if (!el.form.reportValidity()) return;
    const reservationId = el.reservation.value.trim();
    const guest = el.guestAddress.value.trim();
    if (!reservationId || !guest) return;
    focusId = reservationId;
    focusedBooking = null;
    lastFocusedSignature = "";
    scenario = offline ? "offline" : (loseAck ? "ack" : "");
    message(el.bookingMessage, "Preparing the guest's copy…");
    message(el.guestMessage, "Setting up this delivery…");
    try {
      if (offline || loseAck || normal) {
        const changes = normal ? { online: true, dropNextAck: false } : {};
        if (offline) changes.online = false;
        if (loseAck) changes.dropNextAck = true;
        const guestState = await setGuest(changes);
        if (guestState && typeof guestState === "object") renderGuest(guestState);
      }
      const result = await request("/bookings", { method: "POST", body: JSON.stringify({ reservationId, guest }) });
      text(el.receiptReservation, asText(result.reservationId, reservationId));
      text(el.receiptGuest, guest);
      text(el.senderStatus, "Saved and waiting");
      text(el.senderDetail, "Waiting for the guest’s reply.");
      text(el.receiptState, "Booking created");
      el.receiptState.dataset.state = "waiting";
      message(el.bookingMessage, scenarioCopy || `${asText(result.reservationId, reservationId)} saved.`, "success");
      el.reservation.value = nextReservation(reservationId);
      el.nextAction.hidden = !offline;
      if (offline) {
        text(el.nextTitle, "The guest is offline. Let’s reconnect them.");
        text(el.nextCopy, "Saved. Waiting for the guest to reconnect.");
        text(el.scenarioHint, "");
      } else if (loseAck) {
        el.nextAction.hidden = false;
        text(el.nextTitle, "Guest received it · reply was lost.");
        text(el.nextCopy, "One acknowledgement is lost. Bring them online to let retries finish.");
      }
      await readState(true);
      await readState(false);
      if (el.guestMessage.textContent === "Setting up this delivery…") message(el.guestMessage, "");
    } catch (error) {
      const detail = error instanceof Error ? error.message : "Could not create the booking.";
      message(el.bookingMessage, detail, "error");
      message(el.guestMessage, "The booking could not be created. You can try again.", "error");
    }
  }

  async function lookup(code) {
    if (!code) return;
    return enqueue(async () => {
      message(el.lookupResult, "Checking this confirmation…");
      try {
        const result = await request(`/${encodeURIComponent(String(code).trim())}`);
        const details = [`Found booking ${asText(result.reservationId)}.`, result.guest ? `Guest: ${String(result.guest)}.` : "", result.confirmationCode ? `Confirmation: ${String(result.confirmationCode)}.` : ""].filter(Boolean).join(" ");
        message(el.lookupResult, details, "success");
      } catch (error) {
        message(el.lookupResult, error instanceof Error ? error.message : "Could not look up this confirmation.", "error");
      }
    });
  }

  el.resetView.addEventListener("click", () => {
    focusId = "";
    focusedBooking = null;
    lastFocusedSignature = "";
    message(el.bookingMessage, "");
    renderFocused(null, []);
    el.reservation.focus();
  });
  el.reservation.addEventListener("input", () => { reservationEdited = true; });
  el.form.addEventListener("submit", event => {
    event.preventDefault();
    enqueue(() => createBooking({ normal: true }));
  });
  el.lostReceipt.addEventListener("click", () => enqueue(() => createBooking({ offline: true, loseAck: true, scenarioCopy: "Booking saved. Choose “Reconnect the guest” to continue." })));
  el.offline.addEventListener("click", () => enqueue(async () => {
    try {
      const guest = await setGuest({ online: false });
      renderGuest(guest);
      scenario = "offline";
      text(el.scenarioHint, "Create a booking to see it wait for the guest.");
      message(el.guestMessage, "Guest set offline. New deliveries will wait here.", "success");
      await readState(false);
    } catch (error) { message(el.guestMessage, error instanceof Error ? error.message : "Could not update guest availability.", "error"); }
  }));
  el.loseOne.addEventListener("click", () => enqueue(async () => {
    try {
      const guest = await setGuest({ dropNextAck: true });
      renderGuest(guest);
      scenario = "ack";
      text(el.scenarioHint, "One acknowledgement is armed for the next delivery.");
      message(el.guestMessage, "One acknowledgement will be lost on the next delivery.", "success");
      await readState(false);
    } catch (error) { message(el.guestMessage, error instanceof Error ? error.message : "Could not arm the receipt loss.", "error"); }
  }));
  el.onlineToggle.addEventListener("click", () => enqueue(async () => {
    try {
      const guest = await setGuest({ online: !Boolean(state?.guest?.online) });
      renderGuest(guest);
      message(el.guestMessage, `Guest set ${guest.online ? "online" : "offline"}.`, "success");
      await readState(true);
      await readState(false);
    } catch (error) { message(el.guestMessage, error instanceof Error ? error.message : "Could not update guest availability.", "error"); }
  }));
  el.dropAck.addEventListener("click", () => enqueue(async () => {
    try {
      const guest = await setGuest({ dropNextAck: true });
      renderGuest(guest);
      message(el.guestMessage, "One acknowledgement will be lost on the next delivery.", "success");
      await readState(false);
    } catch (error) { message(el.guestMessage, error instanceof Error ? error.message : "Could not arm the receipt loss.", "error"); }
  }));
  el.bringOnline.addEventListener("click", () => enqueue(async () => {
    try {
      const guest = await setGuest({ online: true });
      renderGuest(guest);
      el.nextAction.hidden = true;
      message(el.guestMessage, "Guest is online again. The sender can finish delivery.", "success");
      await readState(true);
      await readState(false);
    } catch (error) { message(el.guestMessage, error instanceof Error ? error.message : "Could not bring the guest online.", "error"); }
  }));
  el.receiptCode.addEventListener("click", () => {
    el.codeValue.value = el.receiptCodeValue.textContent;
    lookup(el.codeValue.value);
  });
  el.lookupForm.addEventListener("submit", event => {
    event.preventDefault();
    if (!el.lookupForm.reportValidity()) return;
    lookup(el.codeValue.value.trim());
  });

  async function poll() {
    if (!document.hidden && actionCount === 0 && !pollInFlight) await serialRefresh();
    pollTimer = window.setTimeout(poll, pollDelay);
  }
  function serialRefresh() {
    if (pollPromise) return pollPromise;
    pollPromise = refresh(false).finally(() => { pollPromise = null; });
    return pollPromise;
  }
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) serialRefresh();
  });

  serialRefresh().finally(() => { pollTimer = window.setTimeout(poll, pollDelay); });
})();
