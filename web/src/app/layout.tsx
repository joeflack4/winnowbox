import { Inbox, ListChecks, Settings, Tags } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";
import { cn } from "@/lib/cn";

const links = [
  { to: "/", label: "Inbox", icon: Inbox, end: true },
  { to: "/actions", label: "Actions", icon: ListChecks, end: false },
  { to: "/classification", label: "Classification", icon: Tags, end: false },
  { to: "/settings", label: "Settings", icon: Settings, end: false },
];

export function Layout() {
  return (
    <div className="mx-auto flex min-h-screen max-w-5xl flex-col gap-4 p-4">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold tracking-tight">Winnowbox</h1>
        <nav aria-label="Main" className="flex gap-1">
          {links.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-2 rounded-lg px-3 py-2 text-sm text-muted hover:bg-surface-2 hover:text-text",
                  isActive && "bg-surface-2 text-text",
                )
              }
            >
              <Icon aria-hidden className="size-4" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      </header>
      <main className="flex-1">
        <Outlet />
      </main>
    </div>
  );
}
