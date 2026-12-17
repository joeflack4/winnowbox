import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { isWebUrl, LinkedText } from "./linkify";

describe("LinkedText", () => {
  it("makes http and https addresses links with the full address as text and a safe rel", () => {
    render(<LinkedText text={"See https://example.com/a/b?x=1&y=2#top and http://example.org/plain."} />);
    const links = screen.getAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["https://example.com/a/b?x=1&y=2#top", "http://example.org/plain"]);
    for (const link of links) {
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
      expect(link).toHaveAttribute("target", "_blank");
      expect(link.getAttribute("href")).toBe(link.textContent);
    }
  });

  it("leaves the sentence punctuation and unbalanced brackets outside the link", () => {
    render(<LinkedText text={"(see https://example.com/x) and https://example.com/wiki/A_(b), ok?"} />);
    expect(screen.getAllByRole("link").map((link) => link.textContent)).toEqual(["https://example.com/x", "https://example.com/wiki/A_(b)"]);
  });

  it.each(["javascript:alert(1)", "mailto:a@example.com", "ftp://example.com/f", "data:text/html,<b>x</b>", "file:///etc/passwd", "www.example.com"])(
    "keeps %s as plain text",
    (text) => {
      render(<LinkedText text={`go to ${text} now`} />);
      expect(screen.queryByRole("link")).toBeNull();
      expect(screen.getByText(/go to/)).toHaveTextContent(text);
    },
  );

  it("renders HTML-looking text as text and keeps line breaks in the text", () => {
    const html = '<script>window.hacked = 1</script><img src=x onerror="window.hacked=1"><b>bold</b>';
    const { container } = render(<LinkedText text={`line one\nline two ${html}`} />);
    expect(container.querySelector("script, img, b")).toBeNull();
    expect(container.textContent).toContain(html);
    expect(container.textContent).toContain("line one\nline two");
    expect(container.firstElementChild?.className).toContain("whitespace-pre-wrap");
  });

  it("only accepts web addresses with a host", () => {
    expect(isWebUrl("https://example.com")).toBe(true);
    expect(isWebUrl("https://")).toBe(false);
    expect(isWebUrl("javascript:alert(1)")).toBe(false);
  });
});
