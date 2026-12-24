import { TooltipProvider } from "@radix-ui/react-tooltip";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";

import { SortableList } from "./SortableList";

test("a move made while the last one is still saving is kept and saved too", async () => {
  const saves: string[][] = [];
  const release: (() => void)[] = [];
  const save = (ids: string[]) => {
    saves.push(ids);
    return new Promise<void>((done) => release.push(done));
  };
  const items = ["a", "b", "c"].map((id) => ({ id }));
  render(
    <TooltipProvider>
      <SortableList items={items} label="Order" itemName={(x) => x.id} renderItem={(x) => x.id} save={save} />
    </TooltipProvider>,
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Move c up" }));
  await user.click(screen.getByRole("button", { name: "Move c up" })); // the first save hasn't answered yet
  expect(saves).toEqual([["a", "c", "b"]]);
  release[0]?.();
  await expect.poll(() => saves).toEqual([["a", "c", "b"], ["c", "a", "b"]]);
  release[1]?.();
  expect((await screen.findAllByRole("listitem"))[0]).toHaveTextContent("c");
});
