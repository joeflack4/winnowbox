import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { axe } from "vitest-axe";
import { describe, expect, it } from "vitest";
import { Providers } from "./providers";
import { routes } from "./router";

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  return render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  );
}

describe("route stubs", () => {
  it.each([
    ["/", "placeholder-WP6"],
    ["/login", "placeholder-WP6"],
    ["/actions", "placeholder-WP8"],
    ["/classification", "placeholder-WP8"],
    ["/settings", "placeholder-WP8"],
  ])("renders %s", (path, testId) => {
    renderAt(path);
    expect(screen.getByTestId(testId)).toBeInTheDocument();
  });

  it("has no accessibility violations on the placeholder page", async () => {
    const { container } = renderAt("/");
    expect(await axe(container)).toHaveNoViolations();
  });
});
