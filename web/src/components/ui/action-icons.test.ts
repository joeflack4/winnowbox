import { describe, expect, it } from "vitest";
import { ACTION_ICONS, FALLBACK_ACTION_ICON, ICON_CHOICES, SEEDED_ACTION_ICONS, getActionIcon, iconForAction } from "./action-icons";

describe("action icons", () => {
  it("offers a picker list of about sixty-plus icons, unique and sorted", () => {
    expect(ICON_CHOICES.length).toBeGreaterThanOrEqual(60);
    const names = ICON_CHOICES.map((choice) => choice.name);
    expect(new Set(names).size).toBe(names.length);
    expect(names).toEqual([...names].sort());
    expect(ICON_CHOICES.find((c) => c.name === "trash-2")?.label).toBe("Trash 2");
  });

  it("maps every seeded action to an icon in the list", () => {
    for (const name of Object.values(SEEDED_ACTION_ICONS)) expect(ACTION_ICONS).toHaveProperty(name);
    expect(Object.keys(SEEDED_ACTION_ICONS)).toEqual(
      expect.arrayContaining(["confirm-classification", "classify", "apply-to-jobs", "classify-all", "archive", "trash", "list-job-postings", "organize-hierarchy", "reply", "forward", "update-workflowy", "propose-workflowy-update"]),
    );
  });

  it("falls back for unknown names, using the seed icon when the key is known", () => {
    expect(getActionIcon("no-such-icon")).toBe(ACTION_ICONS[FALLBACK_ACTION_ICON]);
    expect(getActionIcon(null)).toBe(ACTION_ICONS[FALLBACK_ACTION_ICON]);
    expect(iconForAction({ icon: "mystery", key: "archive" })).toBe(ACTION_ICONS.archive);
    expect(iconForAction({ icon: "mystery", key: null })).toBe(ACTION_ICONS[FALLBACK_ACTION_ICON]);
    expect(iconForAction({ icon: "mail", key: "archive" })).toBe(ACTION_ICONS.mail);
  });

  it("does not treat inherited object keys as icons", () => {
    expect(getActionIcon("constructor")).toBe(ACTION_ICONS[FALLBACK_ACTION_ICON]);
  });
});
