"use strict";

(() => {
  const elements = {
    systemState: document.getElementById("system-state"),
    metricBookings: document.getElementById("metric-bookings"),
    metricPending: document.getElementById("metric-pending"),
    metricGuest: document.getElementById("metric-guest"),
    metricGuestFoot: document.getElementById("metric-guest-foot"),
    metricInbox: document.getElementById("metric-inbox"),
    bookingForm: document.getElementById("booking-form"),
    reservationId: document.getElementById("reservation-id"),
    guestAddress: document.getElementById("guest-address"),
    createButton: document.getElementById("create-booking"),
    bookingMessage: document.getElementById("booking-message"),
    onlineToggle: document.getElementById("online-toggle"),
    onlineHelp: document.getElementById("online-help"),
    dropAck: document.getElementById("drop-ack"),
    guestMessage: document.getElementById("guest-message"),
    bookingRows: document.getElementById("booking-rows"),
    updatedAt: document.getElementById("updated-at"),
    inboxCount: document.getElementById("inbox-count"),
    inboxList: document.getElementById("inbox-list"),
    lookupForm: document.getElementById("lookup-form"),
    confirmationCode: document.getElementById("confirmation-code"),
    lookupResult: document.getElementById("lookup-result")
  };

  let state = null;
  let requestInFlight = false;
  let requestsPending = 0;
  let requestTail = Promise.resolve();
  let pollTimer = null;
  let lastPollError = "";
  let previousBookings = "";
  let previousInbox = "";

  function setMessage(node, message, kind = "") {
    node.textContent = message;
    if (kind) node.dataset.kind = kind;
    else delete node.dataset.kind;
  }

  function setSystemState(message, kind = "") {
    elements.systemState.textContent = message;
    if (kind) elements.systemState.dataset.state = kind;
    else delete elements.systemState.dataset.state;
  }

  function asArray(value) {
    return Array.isArray(value) ? value : [];
  }

  function asText(value, fallback = "—") {
    return value === undefined || value === null || value === "" ? fallback : String(value);
  }

  function formatDate(value) {
    if (!value) return "—";
    const date = new Date(typeof value === "number" ? value * 1000 : value);
    if (Number.isNaN(date.getTime())) return String(value);
    return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
  }

  function makeCell(text, className = "") {
    const cell = document.createElement("td");
    cell.textContent = text;
    if (className) cell.className = className;
    return cell;
  }

  function isAcked(booking) {
    return String(booking.status || "").toUpperCase() === "ACKED";
  }

  function renderBookings(bookings) {
    elements.bookingRows.replaceChildren();
    if (bookings.length === 0) {
      const row = document.createElement("tr");
      row.className = "empty-row";
      const cell = document.createElement("td");
      cell.colSpan = 5;
      cell.textContent = "No bookings yet. Create the first sample above to follow its delivery.";
      row.append(cell);
      elements.bookingRows.append(row);
      return;
    }

    for (const booking of bookings) {
      const row = document.createElement("tr");
      row.append(
        makeCell(asText(booking.reservationId), "mono"),
        makeCell(asText(booking.guest))
      );
      const statusCell = document.createElement("td");
      const pill = document.createElement("span");
      pill.className = "status-pill";
      pill.textContent = asText(booking.status, "UNKNOWN");
      pill.dataset.status = isAcked(booking) ? "acked" : "pending";
      if (booking.lastError) pill.title = String(booking.lastError);
      statusCell.append(pill);
      row.append(statusCell);
      row.append(makeCell(asText(booking.attempts, "0")));
      row.append(makeCell(formatDate(booking.nextAttemptAt)));
      const labels = ["Reservation", "Guest", "Status", "Attempts", "Next retry"];
      Array.from(row.children).forEach((cell, index) => { cell.dataset.label = labels[index]; });
      elements.bookingRows.append(row);
    }
  }

  function renderInbox(inbox) {
    elements.inboxList.replaceChildren();
    const count = inbox.length;
    elements.inboxCount.textContent = `${count} ${count === 1 ? "item" : "items"}`;
    if (count === 0) {
      const empty = document.createElement("li");
      empty.className = "empty-state";
      empty.textContent = "No confirmations received yet.";
      elements.inboxList.append(empty);
      return;
    }

    for (const item of inbox) {
      const entry = document.createElement("li");
      entry.className = "inbox-item";
      const main = document.createElement("div");
      main.className = "inbox-item-main";
      const reservation = document.createElement("strong");
      reservation.textContent = asText(item.reservationId);
      const guest = document.createElement("span");
      guest.textContent = asText(item.guest);
      main.append(reservation, guest);
      const code = document.createElement("button");
      code.type = "button";
      code.title = "Look up this booking";
      code.setAttribute("aria-label", `Look up confirmation ${item.confirmationCode}`);
      code.addEventListener("click", () => {
        elements.confirmationCode.value = item.confirmationCode;
        elements.lookupForm.requestSubmit();
      });
      code.className = "inbox-code mono";
      code.textContent = asText(item.confirmationCode);
      const received = document.createElement("span");
      received.className = "inbox-time";
      received.textContent = `Received ${formatDate(item.receivedAt)} · delivery ${asText(item.deliveryId)}`;
      entry.append(main, code, received);
      elements.inboxList.append(entry);
    }
  }

  function renderGuest(guest) {
    const online = Boolean(guest && guest.online);
    const dropNextAck = Boolean(guest && guest.dropNextAck);
    elements.metricGuest.textContent = online ? "Online" : "Offline";
    elements.metricGuestFoot.textContent = dropNextAck ? "next ACK will be lost" : "simulated availability";
    elements.onlineToggle.setAttribute("aria-checked", String(online));
    elements.onlineToggle.setAttribute("aria-label", `Guest is ${online ? "online" : "offline"}. Activate to turn ${online ? "offline" : "online"}.`);
    elements.onlineHelp.textContent = online ? "Available to receive a confirmation." : "Unavailable; deliveries remain pending.";
    elements.dropAck.textContent = dropNextAck ? "Next ACK is armed" : "Lose next ACK";
    elements.dropAck.setAttribute("aria-pressed", String(dropNextAck));
    elements.dropAck.disabled = requestInFlight || dropNextAck;
    elements.onlineToggle.disabled = requestInFlight;
  }

  function render(nextState) {
    state = nextState;
    const bookings = asArray(state.bookings);
    const guest = state.guest || {};
    const inbox = asArray(guest.inbox);
    const pending = bookings.filter((booking) => !isAcked(booking)).length;
    elements.metricBookings.textContent = String(bookings.length);
    elements.metricPending.textContent = String(pending);
    elements.metricInbox.textContent = String(inbox.length);
    renderGuest(guest);
    const bookingSnapshot = JSON.stringify(bookings);
    const inboxSnapshot = JSON.stringify(inbox);
    if (bookingSnapshot !== previousBookings) { renderBookings(bookings); previousBookings = bookingSnapshot; }
    if (inboxSnapshot !== previousInbox) { renderInbox(inbox); previousInbox = inboxSnapshot; }
    elements.updatedAt.textContent = `Updated ${new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", second: "2-digit" }).format(new Date())}`;
    setSystemState("Live · local simulator", "ready");
  }

  async function readJson(response) {
    const body = await response.json().catch(() => null);
    if (!response.ok) {
      const detail = body && (body.detail || body.message);
      throw new Error(detail ? String(detail) : `Request failed (${response.status})`);
    }
    if (body === null || typeof body !== "object") throw new Error("The server returned an unexpected response.");
    return body;
  }

  async function fetchState() {
    if (requestInFlight || document.hidden) return;
    return performAction(async () => {
      try {
        const response = await fetch("/demo/state", { signal: AbortSignal.timeout(5000), headers: { Accept: "application/json" }, cache: "no-store" });
        const nextState = await readJson(response);
        if (!Array.isArray(nextState.bookings) || !nextState.guest) throw new Error("The server state is missing booking or guest data.");
        const wasUnavailable = Boolean(lastPollError);
        lastPollError = "";
        render(nextState);
        if (wasUnavailable) setMessage(elements.guestMessage, "Connection restored. Showing current guest and delivery state.", "success");
      } catch (error) {
        const message = error instanceof Error ? error.message : "Could not refresh the demo state.";
        if (!lastPollError) setMessage(elements.guestMessage, `Live refresh paused: ${message}. The last displayed state is kept.`, "error");
        lastPollError = message;
        setSystemState("Connection issue · retrying", "error");
      }
    });
  }

  async function performAction(action) {
    requestsPending += 1;
    requestInFlight = true;
    renderGuest(state?.guest || {});
    const result = requestTail.then(action);
    requestTail = result.catch(() => undefined);
    try {
      return await result;
    } finally {
      requestsPending -= 1;
      requestInFlight = requestsPending > 0;
      renderGuest(state?.guest || {});
    }
  }

  async function postJson(path, method, payload) {
    const response = await fetch(path, {
      method,
      signal: AbortSignal.timeout(5000),
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload)
    });
    return readJson(response);
  }

  function nextExampleId(current) {
    const match = /^R-DEMO-(\d+)$/i.exec(current.trim());
    const next = match ? Number(match[1]) + 1 : 2;
    return `R-DEMO-${String(next).padStart(3, "0")}`;
  }

  elements.bookingForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!elements.bookingForm.reportValidity()) return;
    const reservationId = elements.reservationId.value.trim();
    const guest = elements.guestAddress.value.trim();
    if (!reservationId || !guest) return;
    elements.createButton.disabled = true;
    setMessage(elements.bookingMessage, "Creating the booking…");
    try {
      const result = await performAction(() => postJson("/bookings", "POST", { reservationId, guest }));
      if (!result) return;
      setMessage(elements.bookingMessage, `${asText(result.reservationId, reservationId)} created · delivery is ${asText(result.status, "PENDING")}. The confirmation code is shown only in the guest inbox.`, "success");
      elements.reservationId.value = nextExampleId(reservationId);
      elements.createButton.textContent = `Create next example · ${elements.reservationId.value}`;
      await fetchState();
    } catch (error) {
      setMessage(elements.bookingMessage, error instanceof Error ? error.message : "Could not create the booking.", "error");
    } finally {
      elements.createButton.disabled = false;
    }
  });

  elements.onlineToggle.addEventListener("click", async () => {
    if (!state) return;
    const desiredOnline = !Boolean(state.guest.online);
    setMessage(elements.guestMessage, "Updating the simulated guest…");
    try {
      const result = await performAction(() => postJson("/demo/guest", "PATCH", { online: desiredOnline }));
      if (!result) return;
      if (result && typeof result === "object") renderGuest(result);
      setMessage(elements.guestMessage, `Guest set ${desiredOnline ? "online" : "offline"}. Delivery status will refresh below.`, "success");
      await fetchState();
    } catch (error) {
      setMessage(elements.guestMessage, error instanceof Error ? error.message : "Could not update guest availability.", "error");
    }
  });

  elements.dropAck.addEventListener("click", async () => {
    if (!state || state.guest.dropNextAck) return;
    setMessage(elements.guestMessage, "Arming the one-time acknowledgement fault…");
    try {
      const result = await performAction(() => postJson("/demo/guest", "PATCH", { dropNextAck: true }));
      if (!result) return;
      if (result && typeof result === "object") renderGuest(result);
      setMessage(elements.guestMessage, "Armed. The next acknowledgement will be lost once; the guest inbox still deduplicates repeated delivery.", "success");
      await fetchState();
    } catch (error) {
      setMessage(elements.guestMessage, error instanceof Error ? error.message : "Could not arm the acknowledgement fault.", "error");
    }
  });

  elements.lookupForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!elements.lookupForm.reportValidity()) return;
    const code = elements.confirmationCode.value.trim();
    if (!code) return;
    setMessage(elements.lookupResult, "Looking up this confirmation…");
    try {
      const result = await performAction(async () => {
        const response = await fetch(`/${encodeURIComponent(code)}`, { signal: AbortSignal.timeout(5000), headers: { Accept: "application/json" }, cache: "no-store" });
        return readJson(response);
      });
      if (!result) return;
      const details = [
        `Found booking ${asText(result.reservationId)}.`,
        result.guest ? `Guest: ${String(result.guest)}.` : "",
        result.confirmationCode ? `Confirmation: ${String(result.confirmationCode)}.` : ""
      ].filter(Boolean).join(" ");
      setMessage(elements.lookupResult, details, "success");
    } catch (error) {
      setMessage(elements.lookupResult, error instanceof Error ? error.message : "Could not look up this confirmation.", "error");
    }
  });

  function schedulePoll() {
    if (pollTimer !== null) window.clearTimeout(pollTimer);
    pollTimer = window.setTimeout(async () => {
      await fetchState();
      schedulePoll();
    }, 1000);
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) fetchState();
  });

  fetchState().finally(schedulePoll);
})();
