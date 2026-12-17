import { useQueryClient } from "@tanstack/react-query";
import { BrainCircuit, Inbox, ListChecks, LogOut, PlayCircle, RefreshCw, Settings, Tags } from "lucide-react";
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ApiError, request, setCsrfToken } from "@/api/client";
import { isRunnerReady, useActions, useInbox, useSession, useStatus } from "@/api/hooks";
import { useClassifyAll } from "@/api/mutations";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { Tooltip } from "@/components/ui/tooltip";
import { formatSyncedAt } from "@/features/inbox/format";
import { RunDetailsProvider, useRunPolling } from "@/features/inbox";
import { runStartedToast } from "@/features/inbox/commands";
import { cn } from "@/lib/cn";
import { StatusBanners } from "./banners";
import { SyncProvider, useSync } from "./sync";

const links = [
  { to: "/", label: "Inbox", icon: Inbox, end: true },
  { to: "/actions", label: "Actions", icon: ListChecks, end: false },
  { to: "/runs", label: "Runs", icon: PlayCircle, end: false },
  { to: "/classification", label: "Classification", icon: Tags, end: false },
  { to: "/settings", label: "Settings", icon: Settings, end: false },
];

/** The signed-in frame: top bar, banners and the page. Redirects to the login page without a session. */
export function Layout() {
  const session = useSession();
  const location = useLocation();

  if (session.isError && session.error instanceof ApiError && session.error.status === 401) {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }
  if (session.isPending) {
    return (
      <div className="mx-auto max-w-5xl space-y-4 p-4" aria-busy="true" aria-label="Loading">
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-40 w-full" />
      </div>
    );
  }
  if (session.isError) {
    return (
      <div className="mx-auto mt-24 max-w-sm space-y-3 p-4 text-center">
        <p className="font-serif text-lg">Can&rsquo;t reach Winnowbox</p>
        <p className="text-sm text-muted">{session.error instanceof Error ? session.error.message : "Something went wrong."}</p>
        <Button onClick={() => void session.refetch()}>Try again</Button>
      </div>
    );
  }

  return (
    <SyncProvider>
      <RunDetailsProvider>
        <Shell />
      </RunDetailsProvider>
    </SyncProvider>
  );
}

function Shell() {
  useRunPolling();
  return (
    <div className="min-h-screen">
      <a
        href="#main"
        className="sr-only z-50 rounded-lg bg-accent px-3 py-2 text-sm font-medium text-accent-fg focus:not-sr-only focus:absolute focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <TopBar />
      <div className="mx-auto max-w-5xl px-4 pt-4">
        <StatusBanners />
        <main id="main" className="mt-4 outline-none" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}

function Wordmark() {
  return (
    <Link to="/" aria-label="Winnowbox, inbox" className="flex shrink-0 items-center gap-2 rounded-lg pr-1">
      <svg aria-hidden viewBox="0 0 24 24" className="size-6">
        <path d="M12 2.5c3.6 3.2 5.4 6.4 5.4 9.6a5.4 5.4 0 0 1-10.8 0c0-3.2 1.8-6.4 5.4-9.6Z" className="fill-accent" />
        <path d="M12 7v13.5" className="stroke-bg" strokeWidth="1.4" strokeLinecap="round" />
        <path d="M12 11.5 9.4 9.6M12 14.8l-3-2.2M12 11.5l2.6-1.9M12 14.8l3-2.2" className="stroke-bg" strokeWidth="1.2" strokeLinecap="round" fill="none" />
      </svg>
      <span className="hidden font-serif text-lg font-semibold tracking-tight text-text sm:inline">Winnowbox</span>
    </Link>
  );
}

function TopBar() {
  const { syncing, progress, sync } = useSync();
  const inbox = useInbox();
  const status = useStatus();
  const actions = useActions();
  const classifyAll = useClassifyAll();
  const { toast } = useToast();
  const client = useQueryClient();
  const navigate = useNavigate();
  const runnerReady = isRunnerReady(status.data);
  const classifyLabel = actions.data?.find((action) => action.handler === "classify_all")?.label ?? "Classify all";

  const signOut = async () => {
    try {
      await request("POST", "/api/logout", { idempotent: false });
    } catch {
      // Signing out locally is still right if the server is unreachable.
    }
    setCsrfToken(null);
    client.clear();
    navigate("/login", { replace: true });
  };

  const startClassifyAll = () =>
    classifyAll.mutateAsync().then(
      (data) => toast(runStartedToast(classifyLabel, data)),
      () => undefined,
    );

  return (
    <header className="sticky top-0 z-40 border-b border-border/70 bg-bg/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-5xl items-center gap-2 px-4 py-2">
        <Wordmark />
        <nav aria-label="Main" className="flex items-center gap-0.5">
          {links.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              aria-label={label}
              className={({ isActive }) =>
                cn(
                  "relative flex h-8 items-center gap-2 rounded-lg px-2.5 text-sm text-muted transition-colors hover:bg-surface-2 hover:text-text sm:px-3",
                  isActive && "bg-surface-2 text-text after:absolute after:inset-x-2.5 after:-bottom-[0.5625rem] after:h-0.5 after:rounded-full after:bg-accent",
                )
              }
            >
              <Icon aria-hidden className="size-4" strokeWidth={1.75} />
              <span className="hidden md:inline">{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="ml-auto flex items-center gap-1.5">
          <Tooltip content={`Last synced ${formatSyncedAt(inbox.data?.synced_at ?? null)}`}>
            <Button variant="ghost" size="sm" onClick={() => void sync()} disabled={syncing} aria-label="Sync">
              <RefreshCw aria-hidden className={cn("size-4", syncing && "animate-spin")} />
              <span className="hidden sm:inline">Sync</span>
            </Button>
          </Tooltip>
          <Tooltip content={runnerReady ? "Ask Claude to label every Uncategorized email" : "Claude is not connected"}>
            <Button
              variant="primary"
              size="sm"
              aria-disabled={!runnerReady || undefined}
              disabled={classifyAll.isPending}
              onClick={runnerReady ? () => void startClassifyAll() : undefined}
              aria-label={classifyLabel}
            >
              {classifyAll.isPending ? <Spinner className="text-current" /> : <BrainCircuit aria-hidden className="size-4" />}
              <span className="hidden sm:inline">
                {classifyAll.isPending && classifyAll.remaining ? `${classifyLabel}: ${classifyAll.remaining} left` : classifyLabel}
              </span>
            </Button>
          </Tooltip>
          <IconButton icon={LogOut} label="Sign out" onClick={() => void signOut()} />
        </div>
      </div>
      {syncing ? (
        <div className="mx-auto max-w-5xl px-4 pb-1.5">
          <Progress label="Sync progress" done={progress?.done} total={progress?.total} />
          <p role="status" className="mt-1 text-xs text-muted tabular-nums">
            {progress ? `Syncing ${progress.done} of ${progress.total}` : "Syncing"}
          </p>
        </div>
      ) : null}
    </header>
  );
}
