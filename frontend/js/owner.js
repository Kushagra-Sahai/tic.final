const ownerForm = document.getElementById("owner-form");
const ownerStatus = document.getElementById("owner-status");
const driverLinkPreview = document.getElementById("driver-link-preview");
const messagePreview = document.getElementById("message-preview");
const recentSlipList = document.getElementById("recent-slip-list");
const slipInput = document.getElementById("slipNo");
const carSelect = document.getElementById("carNumber");
const driverNameInput = document.getElementById("driverName");
const driverPhoneInput = document.getElementById("driverPhoneNumber");
const guestMobileInput = ownerForm.querySelector('input[name="guestMobile"]');
const ownerSubmitButton = ownerForm.querySelector('button[type="submit"]');
const mainPanelLink = document.getElementById("main-panel-link");
const panelHeading = document.getElementById("panel-heading");
const adminDashboardLink = document.getElementById("admin-dashboard-link");
const employeePanelLink = document.getElementById("employee-panel-link");
const quickMonitorAdminActions = document.getElementById("quick-monitor-admin-actions");

const state = {
  cars: [],
  session: null,
};

function setOwnerStatus(message, type = "info") {
  ownerStatus.className = `status-banner ${type}`;
  ownerStatus.innerHTML = message;
}

function applyPanelBranding(session) {
  const isAdmin = Boolean(session?.isAdmin);
  const panelLabel = isAdmin ? "Owner Panel" : "User Panel";
  const headingLabel = isAdmin
    ? "Owner duty slip management with WhatsApp handoff"
    : "User duty slip management with WhatsApp handoff";

  document.title = `Travel Info Center | ${panelLabel}`;
  if (mainPanelLink) {
    mainPanelLink.textContent = panelLabel;
  }
  if (panelHeading) {
    panelHeading.textContent = headingLabel;
  }
}

function sanitizePhoneForWhatsApp(value) {
  return String(value || "").replace(/[^\d]/g, "");
}

function isMobileDevice() {
  return window.matchMedia("(max-width: 760px), (pointer: coarse)").matches;
}

function buildWhatsAppUrl(phoneNumber, message) {
  const digits = sanitizePhoneForWhatsApp(phoneNumber);
  if (!/^\d{10,15}$/.test(digits)) {
    throw new Error("Driver WhatsApp number is invalid. Check the car record phone number.");
  }
  const params = new URLSearchParams({
    phone: digits,
    text: message,
  });
  return `https://api.whatsapp.com/send?${params.toString()}`;
}

function reserveWhatsAppWindow() {
  if (isMobileDevice()) {
    return null;
  }

  const popup = window.open("", "_blank");
  if (popup) {
    popup.document.title = "Opening WhatsApp";
    popup.document.body.style.fontFamily = "Arial, sans-serif";
    popup.document.body.style.padding = "24px";
    popup.document.body.textContent = "Preparing WhatsApp message...";
  }
  return popup;
}

function normalizeIndianPhone(value) {
  const raw = String(value || "").trim();
  const digits = raw.replace(/\D/g, "");
  if (!digits) {
    return "";
  }
  if (digits.length === 10) {
    return `+91${digits}`;
  }
  if (digits.length === 11 && digits.startsWith("0")) {
    return `+91${digits.slice(1)}`;
  }
  if (digits.length === 12 && digits.startsWith("91")) {
    return `+${digits}`;
  }
  if (raw.startsWith("+")) {
    return `+${digits}`;
  }
  return digits;
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function getStatusClass(status) {
  if (status === "Submitted") {
    return "submitted";
  }
  if (status === "Opening Saved") {
    return "opening";
  }
  return "pending";
}

function buildDriverLink(slipNo, driverToken = "") {
  const params = new URLSearchParams({
    slip: slipNo,
  });
  if (driverToken) {
    params.set("token", driverToken);
  }
  return `${window.location.origin}/driver.html?${params.toString()}`;
}

function buildWhatsAppMessage(values, driverLink) {
  return [
    "Greetings From : TRAVEL INFO CENTER,",
    "",
    "Booking Details",
    `Car Number : ${values.carNumber}`,
    `Driver Name : ${values.driverName}`,
    `Guest Name : ${values.guestName}`,
    `Guest Mobile : ${values.guestMobile}`,
    "",
    `Duty Date : ${values.dutyDate}`,
    `Reporting Time : ${values.startTime}`,
    `Reporting Place : ${values.reportingPlace}`,
    "",
    `DutySlipNO : ${values.slipNo}`,
    "",
    "Driver Duty Link :",
    driverLink,
  ].join("\n");
}

async function autofillSlipNumber(force = false) {
  try {
    const response = await window.Auth.apiFetch("/api/slips/next-number");
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "Unable to prepare duty slip number.");
    }

    if (force || !slipInput.value.trim()) {
      slipInput.value = payload.slipNo || "";
    }
  } catch (error) {
    if (error.message === "AUTH_REQUIRED") {
      return;
    }
  }
}

function renderCarOptions(cars = []) {
  const options = [
    '<option value="">Select car number</option>',
    ...cars.map(
      (car) =>
        `<option value="${escapeHtml(car.car_number)}">${escapeHtml(car.car_number)}</option>`,
    ),
  ];
  carSelect.innerHTML = options.join("");
}

function clearSelectedCar() {
  carSelect.value = "";
  driverNameInput.value = "";
  driverPhoneInput.value = "";
}

function syncSelectedCar() {
  const selected = state.cars.find((car) => car.car_number === carSelect.value);
  driverNameInput.value = selected?.driver_name || "";
  driverPhoneInput.value = selected?.phone || "";
  return selected || null;
}

function renderRecentSlips(items = []) {
  if (!items.length) {
    recentSlipList.innerHTML = '<div class="empty-state">No duty slips created yet.</div>';
    return;
  }

  recentSlipList.innerHTML = items
    .slice(0, 6)
    .map(
      (item) => {
        const driverLink = item.driverAccessToken
          ? buildDriverLink(item.slipNo, item.driverAccessToken)
          : "";

        return `
        <article class="dashboard-item">
          <div class="dashboard-top">
            <div>
              <h3>${escapeHtml(item.slipNo)}</h3>
              <p class="help-text">${escapeHtml(item.guestName)}</p>
            </div>
            <span class="chip ${getStatusClass(item.status)}">
              ${escapeHtml(item.status)}
            </span>
          </div>
          <div class="detail-group">
            <h4 class="detail-section-title">Duty Slip Entry</h4>
            <div class="detail-list">
              <span><strong>Car Number:</strong> ${escapeHtml(item.carNumber)}</span>
              <span><strong>Driver Name:</strong> ${escapeHtml(item.driverName)}</span>
              <span><strong>Guest Mobile:</strong> ${escapeHtml(item.guestMobile)}</span>
              <span><strong>Driver Phone:</strong> ${escapeHtml(item.driverPhoneNumber || item.driverNumber)}</span>
              <span><strong>Duty Date:</strong> ${escapeHtml(item.dutyDate)}</span>
              <span><strong>Start Time:</strong> ${escapeHtml(item.startTime)}</span>
              <span><strong>Reporting Place:</strong> ${escapeHtml(item.reportingPlace)}</span>
              <span><strong>Driver Link:</strong> ${
                driverLink
                  ? `<a class="inline-link" href="${driverLink}" target="_blank" rel="noreferrer">Open secure link</a>`
                  : "Unavailable"
              }</span>
            </div>
          </div>
          <div class="detail-group">
            <h4 class="detail-section-title">Driver Entry</h4>
            ${
              item.status === "Submitted"
                ? `
                  <div class="detail-list">
                    <span><strong>Start Meter:</strong> ${escapeHtml(item.startMeter)}</span>
                    <span><strong>Close Date:</strong> ${escapeHtml(item.closeDate)}</span>
                    <span><strong>Close Time:</strong> ${escapeHtml(item.closeTime)}</span>
                    <span><strong>Close Meter:</strong> ${escapeHtml(item.closeMeter)}</span>
                    <span><strong>Timestamp:</strong> ${escapeHtml(item.timestamp)}</span>
                    <span><strong>Address:</strong> ${escapeHtml(item.address || "-")}</span>
                  </div>
                `
                : item.status === "Opening Saved"
                  ? `
                    <div class="detail-list">
                      <span><strong>Start Meter:</strong> ${escapeHtml(item.startMeter || "-")}</span>
                      <span><strong>Opening Saved:</strong> ${escapeHtml(item.openingSavedAt || item.updatedAt || item.timestamp || "-")}</span>
                      <span><strong>Status:</strong> Closing details are still pending.</span>
                    </div>
                  `
                : '<p class="help-text">Driver submission has not been entered yet.</p>'
            }
          </div>
        </article>
      `;
      },
    )
    .join("");
}

async function loadRecentSlips() {
  try {
    const response = await window.Auth.apiFetch("/api/dashboard");
    const data = await response.json();
    renderRecentSlips(data.items || []);
  } catch (error) {
    if (error.message === "AUTH_REQUIRED") {
      return;
    }
    recentSlipList.innerHTML =
      '<div class="empty-state">Unable to load recent slips right now.</div>';
  }
}

async function loadCars() {
  try {
    const response = await window.Auth.apiFetch("/api/cars");
    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "Unable to load car records.");
    }

    state.cars = payload.cars || [];
    renderCarOptions(state.cars);
    clearSelectedCar();
    const hasCars = state.cars.length > 0;
    carSelect.disabled = !hasCars;
    ownerSubmitButton.disabled = !hasCars;

    if (!hasCars) {
      setOwnerStatus(
        state.session?.isAdmin
          ? "Add a car record from the Admin Dashboard before creating a duty slip."
          : "No car records are available right now. Ask an admin to add a car before creating a duty slip.",
        "info",
      );
    }
  } catch (error) {
    if (error.message === "AUTH_REQUIRED") {
      return;
    }
    ownerSubmitButton.disabled = true;
    carSelect.disabled = true;
    setOwnerStatus(escapeHtml(error.message), "error");
  }
}

async function applyRoleAccess() {
  try {
    const payload = await window.Auth.getSession();
    state.session = payload;
    const isAdmin = Boolean(payload.isAdmin);
    applyPanelBranding(payload);
    if (adminDashboardLink) {
      adminDashboardLink.hidden = !isAdmin;
    }
    if (employeePanelLink) {
      employeePanelLink.hidden = !isAdmin;
    }
    if (quickMonitorAdminActions) {
      quickMonitorAdminActions.hidden = false;
    }
  } catch (error) {
    if (error.message === "AUTH_REQUIRED") {
      return;
    }
  }
}

ownerForm.addEventListener("submit", async (event) => {
  event.preventDefault();

  const selectedCar = syncSelectedCar();
  if (!selectedCar) {
    setOwnerStatus("Please select a registered car number first.", "error");
    return;
  }

  const formData = new FormData(ownerForm);
  const values = Object.fromEntries(formData.entries());
  values.carNumber = String(values.carNumber || "").trim().replaceAll(" ", "").toUpperCase();
  values.slipNo = String(values.slipNo || "").trim().replaceAll(" ", "").toUpperCase();
  values.guestMobile = normalizeIndianPhone(values.guestMobile);
  guestMobileInput.value = values.guestMobile;

  const popup = reserveWhatsAppWindow();
  setOwnerStatus("Saving duty slip and preparing WhatsApp message...", "info");

  try {
    const response = await window.Auth.apiFetch("/api/slips", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(values),
    });

    const payload = await response.json();
    if (!response.ok) {
      throw new Error(payload.error || "Unable to create duty slip.");
    }

    const slip = payload.slip || values;
    const createdSlipNo = slip.slipNo || values.slipNo;
    const driverLink = buildDriverLink(createdSlipNo, slip.driverAccessToken || "");
    const message = buildWhatsAppMessage({ ...slip, slipNo: createdSlipNo }, driverLink);
    const waUrl = buildWhatsAppUrl(slip.driverPhoneNumber || slip.driverNumber, message);

    driverLinkPreview.href = driverLink;
    driverLinkPreview.textContent = driverLink;
    messagePreview.textContent = message;
    setOwnerStatus(
      `Duty slip <strong>${escapeHtml(createdSlipNo)}</strong> created for car <strong>${escapeHtml(
        slip.carNumber,
      )}</strong>. WhatsApp is opening for the linked driver number.`,
      "success",
    );

    if (popup) {
      popup.location.href = waUrl;
    } else if (isMobileDevice()) {
      window.location.assign(waUrl);
    }

    if (!popup) {
      setOwnerStatus(
        `Duty slip saved. <a class="inline-link" href="${waUrl}" target="_blank" rel="noreferrer">Open WhatsApp manually</a>.`,
        "success",
      );
    }

    ownerForm.reset();
    clearSelectedCar();
    window.setTimeout(() => {
      autofillSlipNumber(true);
    }, 0);
    loadRecentSlips();
  } catch (error) {
    if (popup) {
      popup.close();
    }
    if (error.message === "AUTH_REQUIRED") {
      return;
    }
    setOwnerStatus(escapeHtml(error.message), "error");
  }
});

ownerForm.addEventListener("reset", () => {
  window.setTimeout(() => {
    clearSelectedCar();
    autofillSlipNumber(true);
  }, 0);
});

guestMobileInput.addEventListener("blur", () => {
  guestMobileInput.value = normalizeIndianPhone(guestMobileInput.value);
});

carSelect.addEventListener("change", syncSelectedCar);

window.Auth.attachLogout();

(async function initOwnerPage() {
  await applyRoleAccess();
  await Promise.all([loadCars(), autofillSlipNumber(true), loadRecentSlips()]);
})();
