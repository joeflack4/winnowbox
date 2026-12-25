const { invoke } = window.__TAURI_INTERNALS__;
const form = document.getElementById("form");
const input = document.getElementById("address");
const message = document.getElementById("message");
const button = document.getElementById("connect");

function say(text, isError = false) {
  message.textContent = text;
  message.className = isError ? "error" : "";
}

invoke("saved_address").then((saved) => {
  if (saved && !input.value) {
    input.value = saved;
    input.select();
  }
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  button.disabled = true;
  say("Checking…");
  try {
    await invoke("save_address", { typed: input.value });
  } catch (error) {
    say(String(error), true);
  } finally {
    button.disabled = false;
  }
});
