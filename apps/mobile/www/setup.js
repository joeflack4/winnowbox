// The setup screen. The checking and saving happen in the native "Shell" plugin, which iOS can implement too.
const input = document.getElementById("address");
const go = document.getElementById("go");
const error = document.getElementById("error");
const shell = (method, options = {}) => window.Capacitor.nativePromise("Shell", method, options);

shell("saved").then(({ address }) => {
  if (address && !input.value) input.value = address;
});

document.getElementById("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  error.textContent = "";
  go.disabled = true;
  go.textContent = "Checking…";
  try {
    await shell("open", { address: input.value });
  } catch (problem) {
    error.textContent = problem.message;
  }
  go.disabled = false;
  go.textContent = "Open";
});
