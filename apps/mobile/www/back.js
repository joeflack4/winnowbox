// Run inside your Winnowbox when the phone's Back button is pressed. True when it closed something.
// It relies on the web app's markup; e2e/tests/mobile-back.spec.ts holds the two together.
(() => {
  const layer = document.querySelector('[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"]');
  if (layer) {
    // A suggestions list is driven by its text box, which sits outside it.
    const active = document.activeElement;
    const owns = layer.id && active?.getAttribute("aria-controls") === layer.id;
    const target = owns || layer.contains(active) ? active : layer;
    target.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    return true;
  }
  // The first expandable button of a row is its subject, which opens and closes the email.
  const open = [...document.querySelectorAll('li[data-testid^="row-"]')]
    .map((row) => row.querySelector("button[aria-expanded]"))
    .filter((button) => button?.getAttribute("aria-expanded") === "true");
  const onScreen = open.filter((button) => {
    const box = button.closest("li").getBoundingClientRect();
    return box.bottom > 0 && box.top < window.innerHeight;
  });
  const button = (onScreen.length ? onScreen : open).at(-1);
  if (!button) return false;
  button.click();
  return true;
})();
