const loginForm = document.getElementById("login-form");
const loginFeedback = document.getElementById("login-feedback");
const usernameInput = document.getElementById("login-username");
const passwordInput = document.getElementById("login-password");
const loginButton = loginForm.querySelector('button[type="submit"]');

function setLoginFeedback(message = "", type = "info") {
  loginFeedback.className = "login-feedback full-width";
  if (type) {
    loginFeedback.classList.add(type);
  }
  loginFeedback.textContent = message || "\u00A0";
}

function getNextPath() {
  const params = new URLSearchParams(window.location.search);
  const nextPath = params.get("next") || "/";
  return nextPath.startsWith("/") && !nextPath.startsWith("//") ? nextPath : "/";
}

async function readLoginPayload(response) {
  const contentType = String(response.headers.get("content-type") || "").toLowerCase();
  if (contentType.includes("application/json")) {
    return response.json();
  }

  const text = (await response.text()).trim();
  return { error: text };
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginButton.disabled = true;
  setLoginFeedback("Signing in...", "info");

  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        username: usernameInput.value.trim(),
        password: passwordInput.value,
        next: getNextPath(),
      }),
    });

    const payload = await readLoginPayload(response);
    if (!response.ok) {
      if (response.status === 404) {
        throw new Error(
          "Login API not found. This app must run with the Flask backend, not only the uploaded static files.",
        );
      }
      throw new Error(payload.error || "Unable to login.");
    }

    if (!payload || typeof payload !== "object") {
      throw new Error("Invalid login response from server.");
    }
    window.location.href = payload.redirectTo || "/";
  } catch (error) {
    setLoginFeedback(error.message, "error");
    passwordInput.value = "";
    loginButton.disabled = false;
  }
});
