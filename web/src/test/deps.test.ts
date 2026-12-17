import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/mocks/server";
import type { components } from "@/api/types";

// Guards the toolchain later packages rely on: every library is installed and loads.
describe("toolchain", () => {
  it("loads the UI libraries", async () => {
    const [radix, lucide, dnd, sortable, query, router] = await Promise.all([
      import("radix-ui"),
      import("lucide-react"),
      import("@dnd-kit/core"),
      import("@dnd-kit/sortable"),
      import("@tanstack/react-query"),
      import("react-router-dom"),
    ]);
    expect(radix.Dialog).toBeDefined();
    expect(radix.DropdownMenu).toBeDefined();
    expect(radix.Toast).toBeDefined();
    expect(radix.Tooltip).toBeDefined();
    expect(lucide.Archive).toBeDefined();
    expect(dnd.DndContext).toBeDefined();
    expect(dnd.KeyboardSensor).toBeDefined();
    expect(sortable.sortableKeyboardCoordinates).toBeDefined();
    expect(query.QueryClient).toBeDefined();
    expect(router.createBrowserRouter).toBeDefined();
  });

  it("mocks the API with MSW using the generated types", async () => {
    const health: components["schemas"]["Health"] = { ok: true };
    server.use(http.get("http://localhost/api/health", () => HttpResponse.json(health)));
    const res = await fetch("http://localhost/api/health");
    expect(await res.json()).toEqual({ ok: true });
  });
});
