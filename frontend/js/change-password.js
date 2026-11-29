// change-password.js - change your own password (required after a temporary password).
import { api } from "./utils.js";

const form = document.getElementById("password-form");
const messageBox = document.getElementById("message");

function showMessage(text) {
  messageBox.textContent = text;
  messageBox.hidden = false;
}

// Must be signed in. If the change is required, hide the "back" link.
try {
  const me = await api("/api/auth/me");
  if (me.must_change_password) {
    document.getElementById("intro").textContent =
      "You signed in with a temporary password. Please choose your own password first.";
    document.getElementById("back").hidden = true;
  }
} catch {
  location.href = "/login.html";
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const { current_password, new_password, confirm } = Object.fromEntries(new FormData(form));
  if (new_password !== confirm) {
    showMessage("The two new passwords do not match.");
    return;
  }
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    await api("/api/auth/change-password", { method: "POST", body: { current_password, new_password } });
    location.href = "/dashboard.html";
  } catch (error) {
    showMessage(error.message);
  } finally {
    button.disabled = false;
  }
});
