import { useEffect, useRef, type MouseEvent } from "react";
import { useNavigate } from "react-router-dom";

/**
 * One of the help service's custom elements. Its script is served by this app (`/api/help/static/`), so the Content
 * Security Policy stays as strict as it is. The element is made here, after its script, with plain attributes.
 * Links in it to the help pages change the page without loading the app anew.
 */
export function ServiceElement({ tag, script, attributes, onHide }: {
  tag: "multipaas-help" | "multipaas-help-pages" | "multipaas-help-desk";
  script: "widget" | "pages" | "desk";
  attributes: Record<string, string>;
  onHide?: () => void;
}) {
  const holder = useRef<HTMLDivElement>(null);
  const element = useRef<HTMLElement | null>(null);
  const latest = useRef({ attributes, onHide });
  const navigate = useNavigate();

  useEffect(() => {
    latest.current = { attributes, onHide };
    if (element.current) apply(element.current, attributes);
  }, [attributes, onHide]);

  useEffect(() => {
    let current = true;
    const hide = () => latest.current.onHide?.();
    void import(/* @vite-ignore */ `/api/help/static/${script}.js`).then(
      () => {
        if (!current || !holder.current) return;
        const made = document.createElement(tag);
        apply(made, latest.current.attributes);
        made.addEventListener("help-hide", hide);
        holder.current.replaceChildren(made);
        element.current = made;
      },
      () => {
        if (current && holder.current && tag !== "multipaas-help") {
          holder.current.textContent = "The help assistant isn't answering. Reload the page to try again.";
        }
      },
    );
    return () => {
      current = false;
      element.current?.removeEventListener("help-hide", hide);
      element.current?.remove();
      element.current = null;
    };
  }, [tag, script]);

  // The links are inside the element's shadow root: the path of the click still has them.
  const follow = (event: MouseEvent) => {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const link = event.nativeEvent.composedPath().find((node) => node instanceof HTMLAnchorElement);
    const href = link?.getAttribute("href") ?? "";
    if (link?.target !== "_blank" && /^\/help(\/|$)/.test(href)) {
      event.preventDefault();
      void navigate(href);
    }
  };

  // The keyboard reaches the links inside, and Enter on one is a click that arrives here too.
  // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-static-element-interactions
  return <div ref={holder} onClick={follow} className="contents" />;
}

function apply(element: HTMLElement, attributes: Record<string, string>): void {
  for (const [name, value] of Object.entries(attributes)) {
    if (element.getAttribute(name) !== value) element.setAttribute(name, value);
  }
}

/** Winnowbox is dark, with a wheat gold accent (`index.css`). */
export const LOOK = { theme: "dark", accent: "#e6b450" } as const;
