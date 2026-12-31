/**
 * The pictures of shown messages are asked for a few at a time (ticket 113). The server holds only a handful of
 * picture requests per person and refuses more, so a newsletter with forty of them must not ask for all at once.
 * The message's frame runs no script, so this is done from the page, by looking.
 */
export const AT_ONCE = 4;
/** Times one picture is asked for, and the pause before asking again. */
const TRIES = 3;
const PAUSE_MS = 2500;

/** Being loaded now, in all open messages together. */
const loading = new Set<HTMLImageElement>();

/** The same HTML with this app's pictures held back until `loadPictures` asks for them. */
export function holdBack(html: string): string {
  return html.replaceAll(' src="/api/mail-image?', ' data-src="/api/mail-image?');
}

/** Ask for a frame's held-back pictures. `onPicture` runs as each arrives. Returns how to stop. */
export function loadPictures(doc: Document, onPicture: () => void): () => void {
  const images = [...doc.querySelectorAll<HTMLImageElement>("img[data-src]")];
  const tries = new Map<HTMLImageElement, number>();
  const notBefore = new Map<HTMLImageElement, number>();
  const waiting = [...images];
  let timer: number | undefined;

  const tick = () => {
    for (const image of images) {
      if (!loading.has(image) || !image.complete) continue;
      loading.delete(image);
      if (image.naturalWidth > 0) onPicture();
      else if ((tries.get(image) ?? 0) < TRIES) {
        notBefore.set(image, Date.now() + PAUSE_MS * (tries.get(image) ?? 1));
        waiting.push(image);
      }
    }
    for (let at = 0; at < waiting.length && loading.size < AT_ONCE; ) {
      const image = waiting[at]!;
      if ((notBefore.get(image) ?? 0) > Date.now()) {
        at += 1;
        continue;
      }
      waiting.splice(at, 1);
      tries.set(image, (tries.get(image) ?? 0) + 1);
      loading.add(image);
      image.setAttribute("src", image.dataset.src!);
    }
    if (waiting.length === 0 && !images.some((image) => loading.has(image))) stop();
  };
  const stop = () => {
    window.clearInterval(timer);
    images.forEach((image) => loading.delete(image));
  };

  if (images.length > 0) {
    timer = window.setInterval(tick, 100);
    tick();
  }
  return stop;
}
