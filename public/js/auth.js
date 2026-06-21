function redirectToLogin(nextPath = `${window.location.pathname}${window.location.search}`) {
  const loginUrl = new URL("/login", window.location.origin);
  loginUrl.searchParams.set("next", nextPath || "/");
  window.location.href = loginUrl.toString();
}

async function apiFetch(url, options = {}) {
  const response = await fetch(url, options);
  if (response.status === 401) {
    redirectToLogin();
    throw new Error("AUTH_REQUIRED");
  }
  return response;
}

function attachLogout(buttonId = "logout-button") {
  const button = document.getElementById(buttonId);
  if (!button) {
    return;
  }

  button.addEventListener("click", async () => {
    try {
      await fetch("/api/logout", { method: "POST" });
    } finally {
      redirectToLogin("/login");
    }
  });
}

async function getSession() {
  const response = await apiFetch("/api/session");
  return response.json();
}

window.Auth = {
  apiFetch,
  attachLogout,
  getSession,
  redirectToLogin,
};
