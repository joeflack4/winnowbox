import { useState } from "react";
import { createPortal } from "react-dom";
import { useQueryClient } from "@tanstack/react-query";
import { BrainCircuit, Inbox, ListChecks, LogOut, PlayCircle, RefreshCw, Settings, Sparkles, Tags } from "lucide-react";
import { Link, Navigate, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { ApiError } from "@/api/client";
import type { Feature } from "@/api/models";
import { isRunnerReady, useActions, useInbox, useSession, useStatus } from "@/api/hooks";
import { AI_GROUP, useClassifyAll } from "@/api/mutations";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { IconButton } from "@/components/ui/icon-button";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { signOut } from "@/features/account/signOut";
import { HelpRobot } from "@/features/help";
import { forgetHelpChat } from "@/features/help/chat";
import { Tooltip } from "@/components/ui/tooltip";
import { formatSyncedAt } from "@/features/inbox/format";
import { RunDetailsProvider, useRunPolling } from "@/features/inbox";
import { AiNoticeDialog } from "@/features/skills/AiNoticeDialog";
import { cannotAsk } from "@/features/local-ai/client";
import { classifyPace, LOCAL_AI, roughTime } from "@/features/local-ai/config";
import { sayCannot } from "@/features/local-ai/jobs";
import { LocalAiActivity } from "@/features/local-ai/LocalAiActivity";
import { runStartedToast } from "@/features/inbox/commands";
import { cn } from "@/lib/cn";
import { StatusBanners } from "./banners";
import { SyncProvider, useSync } from "./sync";

/** The pages, and the feature each one belongs to (Settings belongs to everybody). */
const links = [
  { to: "/", label: "Inbox", icon: Inbox, end: true, feature: "inbox" },
  { to: "/fresh-start", label: "Fresh Start", icon: Sparkles, end: false, feature: "fresh_start" },
  { to: "/actions", label: "Actions", icon: ListChecks, end: false, feature: "inbox" },
  { to: "/runs", label: "Runs", icon: PlayCircle, end: false, feature: "inbox" },
  { to: "/classification", label: "Classification", icon: Tags, end: false, feature: "inbox" },
  { to: "/settings", label: "Settings", icon: Settings, end: false, feature: null },
] as const;

function useHas(feature: Feature): boolean {
  return useSession().data?.user.features.includes(feature) ?? false;
}

/** A page of one feature. Without it, `/` and every other page goes to the one the person has. */
export function Needs({ feature }: { feature: Feature }) {
  if (useHas(feature)) return <Outlet />;
  return <Navigate to={feature === "inbox" ? "/fresh-start" : "/"} replace />;
}

/** The signed-in frame: top bar, banners and the page. Redirects to the login page without a session. */
export function Layout() {
  const session = useSession();
  const location = useLocation();

  if (session.isError && session.error instanceof ApiError && session.error.status === 401) {
    forgetHelpChat(); // whoever signs in next in this tab starts with an empty chat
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

  const { user } = session.data;
  if (user.must_change_password) return <Navigate to="/password" replace />;
  const inbox = user.features.includes("inbox");

  return (
    // Keyed by person, so nothing typed or ticked carries over to someone else.
    <SyncProvider key={user.email} enabled={inbox}>
      <AiNoticeDialog />
      <LocalAiActivity />
      <RunDetailsProvider>
        <Shell inbox={inbox} />
      </RunDetailsProvider>
    </SyncProvider>
  );
}

function RunPolling() {
  useRunPolling();
  return null;
}

function Shell({ inbox }: { inbox: boolean }) {
  return (
    <div className="min-h-screen">
      {inbox ? <RunPolling /> : null}
      <a
        href="#main"
        className="sr-only z-50 rounded-lg bg-accent px-3 py-2 text-sm font-medium text-accent-fg focus:not-sr-only focus:absolute focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <TopBar inbox={inbox} />
      <div className="mx-auto max-w-5xl px-4 pt-4">
        <StatusBanners />
        <main id="main" className="mt-4 outline-none" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
      <HelpRobot />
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

function TopBar({ inbox }: { inbox: boolean }) {
  const { syncing, progress } = useSync();
  const session = useSession();
  const client = useQueryClient();
  const navigate = useNavigate();
  const features = session.data?.user.features ?? [];
  // A second line under the bar on a phone, for what the first has no room for.
  const [below, setBelow] = useState<HTMLElement | null>(null);

  return (
    <header className="sticky top-0 z-40 border-b border-border/70 bg-bg/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-5xl items-center gap-1.5 px-3 py-2 sm:gap-2 sm:px-4">
        <Wordmark />
        <nav aria-label="Main" className="flex items-center gap-0.5">
          {links
            .filter((item) => item.feature === null || features.includes(item.feature))
            .map(({ to, label, icon: Icon, end }) => (
              <NavLink
                key={to}
                to={to}
                end={end}
                aria-label={label}
                className={({ isActive }) =>
                  cn(
                    "relative flex h-8 items-center gap-1.5 rounded-lg px-1.5 text-sm whitespace-nowrap text-muted transition-colors hover:bg-surface-2 hover:text-text sm:px-2.5",
                    isActive && "bg-surface-2 text-text after:absolute after:inset-x-2 after:-bottom-[0.5625rem] after:h-0.5 after:rounded-full after:bg-accent",
                  )
                }
              >
                <Icon aria-hidden className="size-4" strokeWidth={1.75} />
                <span className="hidden lg:inline">{label}</span>
              </NavLink>
            ))}
        </nav>

        <div className="ml-auto flex items-center gap-1 sm:gap-1.5">
          {inbox ? <InboxTools below={below} /> : null}
          <IconButton icon={LogOut} label="Sign out" onClick={() => void signOut(client).then(() => navigate("/login", { replace: true }))} />
        </div>
      </div>
      <div ref={setBelow} />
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

/** Sync and Classify all: only where there is an inbox. */
function InboxTools({ below }: { below: HTMLElement | null }) {
  const { syncing, sync } = useSync();
  const inbox = useInbox();
  const status = useStatus();
  const actions = useActions();
  const classifyAll = useClassifyAll();
  const { toast } = useToast();
  const runnerReady = isRunnerReady(status.data);
  const user = useSession().data?.user;
  const offReason = user && !user.is_owner && user.mailbox !== "sample" ? "AI features are off for connected Gmail" : "Claude is not connected";
  const classifyLabel = actions.data?.find((action) => action.handler === "classify_all")?.label ?? "Classify all";

  const classify = status.data?.classify;
  // On the person's own AI, or kept from it: the server says. Otherwise it is up to the runner, as before.
  const ready = classify && (classify.by !== "default" || classify.all_reason) ? !classify.all_reason : runnerReady;
  const why = classify?.all_reason ?? offReason;
  const local = classify?.ai === LOCAL_AI;
  const asks = classify?.by === "ai" ? (local ? "the model on your computer" : classify.name) : "Claude";

  const [asking, setAsking] = useState(false);
  const theirs = classify?.by === "ai";
  const waiting = inbox.data?.sections.find((section) => section.kind === "uncategorized")?.thread_ids.length ?? 0;
  const requests = Math.ceil(waiting / AI_GROUP);
  const running = theirs && classifyAll.isPending;
  const pace = local && asking ? classifyPace() : null;
  const howMany = `${waiting} ${waiting === 1 ? "email" : "emails"}, about ${requests} ${requests === 1 ? "request" : "requests"}`;

  const startClassifyAll = () =>
    // Refused emails cost extra requests: it stops at about twice the number shown (and a group's worth, for few).
    classifyAll.mutateAsync(theirs ? 2 * requests + AI_GROUP : undefined).then(
      (data) => toast(runStartedToast(classifyLabel, data, false, (id) => inbox.data?.threads[id]?.subject)),
      () => undefined,
    );

  return (
    <>
          <Tooltip content={`Last synced ${formatSyncedAt(inbox.data?.synced_at ?? null)}`}>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => void sync()}
              disabled={syncing}
              aria-label="Sync"
              className={cn(running && "max-md:hidden")} // on a phone its tooltip would cover the progress line
            >
              <RefreshCw aria-hidden className={cn("size-4", syncing && "animate-spin")} />
              <span className="hidden md:inline">Sync</span>
            </Button>
          </Tooltip>
          <Tooltip content={ready ? `Ask ${asks} to label every Uncategorized email` : why}>
            <Button
              variant="primary"
              size="sm"
              aria-disabled={!ready || undefined}
              disabled={classifyAll.isPending}
              onClick={
                ready
                  ? // On the person's own AI every request is paid for, so they are told how many first.
                    () => {
                      const cannot = local && waiting > 0 ? cannotAsk() : null;
                      if (cannot) sayCannot(cannot);
                      else if (theirs && waiting > 0) setAsking(true);
                      else void startClassifyAll();
                    }
                  : classify?.all_reason
                    ? () => toast({ title: classifyLabel, description: why, tone: "info" }) // a phone shows no tooltip
                    : undefined
              }
              aria-label={classifyLabel}
            >
              {classifyAll.isPending ? <Spinner className="text-current" /> : <BrainCircuit aria-hidden className="size-4" />}
              <span className="hidden md:inline">{classifyLabel}</span>
            </Button>
          </Tooltip>
          {/* The bar is full with its buttons alone, at any width: how far it is, and Stop, get a line under it. */}
          {below && (running || (classifyAll.isPending && classifyAll.remaining))
            ? createPortal(
                <div className="mx-auto flex max-w-5xl items-center justify-end gap-2 px-3 pb-1.5 sm:px-4">
                  <p role="status" className="min-w-0 text-sm text-muted tabular-nums">
                    {classifyAll.remaining
                      ? `${classifyLabel}: ${classifyAll.remaining} left${local && classifyAll.left ? `, ${roughTime(classifyAll.left)}` : ""}`
                      : `${classifyLabel} is running`}
                  </p>
                  {running ? (
                    <Button variant="ghost" size="sm" disabled={classifyAll.stopping} onClick={classifyAll.stop} aria-label={`Stop ${classifyLabel}`}>
                      {classifyAll.stopping ? "Stopping" : "Stop"}
                    </Button>
                  ) : null}
                </div>,
                below,
              )
            : null}
          <ConfirmDialog
            open={asking}
            onOpenChange={setAsking}
            title={`${classifyLabel} with ${local ? "your computer's model" : (classify?.name ?? "your AI")}?`}
            description={
              local
                ? `${howMany} to your computer, more if the model can't do some. ${pace ? `Roughly ${roughTime(pace * requests)}, going by last time.` : "How long it takes shows after the first answers."} Keep this page open. You can stop it part way; what is done is kept.`
                : `${howMany} to ${classify?.name}${classify?.ai?.startsWith("own:") ? ", on your account" : ""}${classify?.ai?.startsWith("hosted:") ? ", within your daily limit" : ""}, more if the AI refuses some. You can stop it part way; what is done is kept.`
            }
            confirmLabel={classifyLabel}
            tone="primary"
            onConfirm={() => void startClassifyAll()}
          />
    </>
  );
}
