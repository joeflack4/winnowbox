import { useId, useState, type KeyboardEvent } from "react";
import type { SkillInfo } from "./skills";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/cn";

const SOURCE_TEXT: Record<SkillInfo["source"], string> = {
  seed: "Default",
  runner: "From Claude",
  typed: "Typed before",
};

export interface SkillComboboxProps {
  id: string;
  value: string;
  onChange: (value: string) => void;
  suggestions: readonly SkillInfo[];
  describedBy?: string;
  invalid?: boolean;
}

/** A text box with a list of suggested skills. Any text is allowed, so a new skill can be typed. */
export function SkillCombobox({ id, value, onChange, suggestions, describedBy, invalid }: SkillComboboxProps) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const listId = useId();
  const needle = value.trim().toLowerCase();
  const matches = suggestions.filter((skill) => !needle || skill.name.toLowerCase().includes(needle) || skill.description.toLowerCase().includes(needle));
  const expanded = open && matches.length > 0;
  const optionId = (index: number) => `${listId}-${index}`;

  const choose = (skill: SkillInfo) => {
    onChange(skill.name);
    setOpen(false);
    setActive(-1);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setOpen(true);
      setActive((index) => (matches.length === 0 ? -1 : (index + 1) % matches.length));
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      setActive((index) => (matches.length === 0 ? -1 : (index <= 0 ? matches.length : index) - 1));
    } else if (event.key === "Enter" && expanded && active >= 0) {
      event.preventDefault();
      const picked = matches[active];
      if (picked) choose(picked);
    } else if (event.key === "Escape" && expanded) {
      setOpen(false);
      setActive(-1);
    }
  };

  return (
    <div>
      <Input
        id={id}
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={expanded ? listId : undefined}
        aria-activedescendant={expanded && active >= 0 ? optionId(active) : undefined}
        aria-describedby={describedBy}
        aria-invalid={invalid ? true : undefined}
        autoComplete="off"
        spellCheck={false}
        value={value}
        placeholder="Pick a skill or type its name"
        onChange={(event) => {
          onChange(event.target.value);
          setOpen(true);
          setActive(-1);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
      />
      {expanded ? (
        <ul
          id={listId}
          role="listbox"
          aria-label="Suggested skills"
          className="mt-1 max-h-44 overflow-y-auto rounded-lg border border-border-strong bg-surface-2 p-1"
        >
          {matches.map((skill, index) => (
            <li
              key={skill.name}
              id={optionId(index)}
              role="option"
              aria-selected={index === active}
              onMouseDown={(event) => {
                event.preventDefault();
                choose(skill);
              }}
              className={cn("cursor-pointer rounded-md px-2 py-1.5 text-sm", index === active ? "bg-surface-3" : "hover:bg-surface-3")}
            >
              <span className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-xs">{skill.name}</span>
                <span className="shrink-0 text-[0.6875rem] text-muted">{SOURCE_TEXT[skill.source]}</span>
              </span>
              {skill.description ? <span className="line-clamp-2 block text-xs text-muted">{skill.description}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
