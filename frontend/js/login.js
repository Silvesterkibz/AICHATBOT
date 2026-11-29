// login.js - the staff sign-in page.
import { api } from "./utils.js";

const form = document.getElementById("login-form");
const messageBox = document.getElementById("message");

function showMessage(text) {
  messageBox.textContent = text;
  messageBox.hidden = false;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const { email, password } = Object.fromEntries(new FormData(form));
    const result = await api("/api/auth/login", { method: "POST", body: { email, password } });
    // New accounts and reset passwords must be changed first.
    location.href = result.must_change_password ? "/change-password.html" : "/dashboard.html";
  } catch (error) {
    showMessage(error.message);
    form.password.value = "";
  } finally {
    button.disabled = false;
  }
});
