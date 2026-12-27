import { useEffect, useMemo, useState } from "react";
import { isRunnerReady, useActions, useInbox, useSettings, useStatus } from "@/api/hooks";
import type { Action, RunSummary, Section } from "@/api/models";
import { usePendingThreads } from "@/api/pending";
import { resultToast } from "@/api/mutations";
import { Banner } from "@/components/ui/banner";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { BulkBar } from "@/features/bulk";
import { useBottomBar } from "@/features/help/useBottomBar";
import { JobPanel } from "@/features/jobs";
import { useCollapsedSections } from "./collapse";
import { useInboxCommands, type RowContext } from "./commands";
import { useIgnore } from "./ignore";
import { formatSyncedAt } from "./format";
import { useRunDetails } from "./runs";
import { SectionView } from "./SectionView";
import { useSelection } from "./selection";
import type { ThreadFocus } from "./slots";
import { LabelMenuHost, type OpenLabelMenu } from "./LabelMenuHost";
import { ThreadRow } from "./ThreadRow";
import { useRowPlaces } from "./useRowPlaces";
import { useWide } from "./useWide";

const IGNORED_OPEN = "ignored-open";

const rowKey = (sectionKey: string, threadId: string) => `${sectionKey}\u0000${threadId}`;

/** The inbox: collapsible sections of rows, with threads opening in place and a bulk bar for selections. */
export function InboxPage() {
  const inbox = useInbox();
  const actions = useActions();
  const status = useStatus();
  const pending = usePendingThreads();
  const selection = useSelection();
  const { collapsed, toggle } = useCollapsedSections();
  const { openRun } = useRunDetails();
  const settings = useSettings();
  const places = useRowPlaces(settings.data?.row_buttons);
  const wide = useWide();
  const bottomBar = useBottomBar();
  const [labelMenu, setLabelMenu] = useState<OpenLabelMenu | null>(null);

  // Which copies of a thread are open. `null` means open without a focus request.
  const [open, setOpen] = useState<ReadonlyMap<string, ThreadFocus | null>>(new Map());
  const [jobPanel, setJobPanel] = useState<{ context: RowContext; action: Action } | null>(null);
  const [deleting, setDeleting] = useState<RowContext | null>(null);

  const runnerReady = isRunnerReady(status.data);
  const data = inbox.data;
  const allActions = actions.data;
  const actionById = useMemo(() => new Map((allActions ?? []).map((action) => [action.id, action])), [allActions]);

  const runByThread = useMemo(() => {
    const map = new Map<string, RunSummary>();
    for (const run of data?.active_runs ?? []) for (const id of run.thread_ids) if (!map.has(id)) map.set(id, run);
    return map;
  }, [data?.active_runs]);

  const { prune } = selection;
  useEffect(() => {
    if (data) prune((id) => id in data.threads);
  }, [data, prune]);

  const { invoke, deleteThread, archiveRow, moveRow } = useInboxCommands({
    openThread: ({ thread, section }, focus) =>
      setOpen((previous) => new Map(previous).set(rowKey(section.key, thread.id), focus)),
    openJobPanel: (context, action) => setJobPanel({ context, action }),
    askDelete: setDeleting,
  });

  const { toast } = useToast();
  const { stopIgnoring } = useIgnore(data?.labels ?? []);
  const stopIgnoringRow = (threadId: string) =>
    stopIgnoring([threadId]).then(
      (answer) => toast(resultToast(answer.results, "Stopped ignoring", "Stopped ignoring")),
      () => undefined,
    );

  const toggleOpen = (sectionKey: string, threadId: string) =>
    setOpen((previous) => {
      const next = new Map(previous);
      const key = rowKey(sectionKey, threadId);
      if (next.has(key)) next.delete(key);
      else next.set(key, null);
      return next;
    });

  if (inbox.isPending) return <InboxSkeleton />;
  if (inbox.isError || !data) {
    return (
      <Banner
        tone="danger"
        action={
          <Button size="sm" variant="secondary" onClick={() => void inbox.refetch()}>
            Try again
          </Button>
        }
      >
        Couldn&rsquo;t load the inbox.
      </Banner>
    );
  }

  const totalThreads = Object.keys(data.threads).length;
  const gmailOff = status.data?.gmail.state === "not_connected" || status.data?.gmail.state === "disconnected";
  const listPostings = allActions?.find((action) => action.key === "list-job-postings") ?? null;

  const renderRows = (section: Section) =>
    section.thread_ids.map((id) => {
      const thread = data.threads[id];
      if (!thread) return null;
      const rowActions = section.action_ids.flatMap((actionId) => actionById.get(actionId) ?? []);
      const key = rowKey(section.key, id);
      return (
        <ThreadRow
          key={key}
          thread={thread}
          section={section}
          actions={rowActions}
          runnerReady={runnerReady}
          selected={selection.has(id)}
          pending={pending.has(id)}
          run={runByThread.get(id)}
          open={open.has(key)}
          focus={open.get(key) ?? null}
          onToggleSelect={() => selection.toggle(id, section.key)}
          onToggleOpen={() => toggleOpen(section.key, id)}
          onInvoke={(action) => invoke(action, { thread, section })}
          onOpenRun={openRun}
          labels={data.labels}
          places={places}
          onArchive={() => void archiveRow(thread)}
          onDelete={() => setDeleting({ thread, section })}
          onStopIgnoring={section.kind === "ignored" ? () => void stopIgnoringRow(id) : undefined}
          onMove={(label) => void moveRow(thread, label?.id ?? null, label?.name ?? "")}
          onToggleLabels={() =>
            setLabelMenu((current) =>
              current && current.sectionKey === section.key && current.threadId === id
                ? null
                : { sectionKey: section.key, threadId: id, subject: thread.subject.trim() || "(no subject)" },
            )
          }
        />
      );
    });

  // The select-all box of a section: threads still being changed can't be ticked, so they don't count.
  const selectAllProps = (section: Section) => {
    const ids = section.thread_ids.filter((id) => id in data.threads && !pending.has(id));
    return {
      selectable: ids.length,
      selected: ids.filter((id) => selection.has(id)).length,
      onSelectAll: (on: boolean) => selection.setMany(ids, section.key, on),
    };
  };

  return (
    <div className="space-y-4 pb-24">
      <h1 className="sr-only">Inbox</h1>
      {wide ? (
        // Tablet and desktop: one sticky strip under the navbar. It holds the summary line until something is
        // checked, and the bulk bar after, at the same height, so the list below never jumps.
        <div className="sticky top-[var(--app-header-h)] z-30 -mx-1 flex min-h-14 flex-col justify-center">
          {selection.items.length > 0 ? (
          <BulkBar
            items={selection.items}
            sections={data.sections}
            labels={data.labels}
            actions={allActions ?? []}
            threads={data.threads}
            runnerReady={runnerReady}
            onClear={selection.clear}
            onRetain={selection.retain}
          />
          ) : (
            <div className="px-2">
      <p className="text-sm text-muted">
        <span className="tabular-nums">{totalThreads}</span> {totalThreads === 1 ? "email" : "emails"} in your inbox
        {data.synced_at ? <> · synced {formatSyncedAt(data.synced_at)}</> : null}
        {!data.complete && data.synced_at ? <> · still loading</> : null}
      </p>
            </div>
          )}
        </div>
      ) : (
      <p className="px-1 text-sm text-muted">
        <span className="tabular-nums">{totalThreads}</span> {totalThreads === 1 ? "email" : "emails"} in your inbox
        {data.synced_at ? <> · synced {formatSyncedAt(data.synced_at)}</> : null}
        {!data.complete && data.synced_at ? <> · still loading</> : null}
      </p>
      )}

      {data.sections.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-border-strong px-6 py-14 text-center">
          <p className="font-serif text-lg text-text">{gmailOff ? "No mailbox connected" : "Inbox is empty."}</p>
          <p className="mt-1 text-sm text-muted">
            {gmailOff ? "Your emails will appear here once Gmail is connected." : "Nothing here yet. Press Sync to check Gmail."}
          </p>
        </div>
      ) : (
        data.sections.map((section) => (
          <SectionView
            key={section.key}
            section={section}
            // Ignored starts closed, so what is remembered for it is that it was opened.
            collapsed={section.kind === "ignored" ? !collapsed.has(IGNORED_OPEN) : collapsed.has(section.key)}
            onToggle={() => toggle(section.kind === "ignored" ? IGNORED_OPEN : section.key)}
            emptyText={totalThreads === 0 ? "Inbox is empty." : "Nothing to sort"}
            {...selectAllProps(section)}
          >
            {renderRows(section)}
          </SectionView>
        ))
      )}

      {!wide && selection.items.length > 0 ? (
        <div ref={bottomBar} className="sticky bottom-3 z-30">
          <BulkBar
            items={selection.items}
            sections={data.sections}
            labels={data.labels}
            actions={allActions ?? []}
            threads={data.threads}
            runnerReady={runnerReady}
            onClear={selection.clear}
            onRetain={selection.retain}
          />
        </div>
      ) : null}

      <LabelMenuHost
        menu={labelMenu}
        onClose={() => setLabelMenu(null)}
        labels={data.labels}
        thread={labelMenu ? data.threads[labelMenu.threadId] : undefined}
        layoutKey={data}
      />

      {jobPanel ? (
        <JobPanel
          thread={jobPanel.context.thread}
          sectionKey={jobPanel.context.section.key}
          action={jobPanel.action}
          listPostingsAction={listPostings}
          runnerReady={runnerReady}
          onClose={() => setJobPanel(null)}
        />
      ) : null}

      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(next) => !next && setDeleting(null)}
        title="Delete this email?"
        description="It moves to Gmail's trash, where it stays for 30 days."
        confirmLabel="Delete"
        onConfirm={() => {
          if (deleting) void deleteThread(deleting.thread);
          setDeleting(null);
        }}
      />
    </div>
  );
}

function InboxSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Loading the inbox">
      {[4, 3, 2].map((rows, index) => (
        <div key={index} className="overflow-hidden rounded-2xl border border-border bg-surface/90">
          <div className="flex items-center gap-3 px-3 py-3">
            <Skeleton className="size-4" />
            <Skeleton className="h-4 w-32" />
          </div>
          {Array.from({ length: rows }, (_, row) => (
            <div key={row} className="flex items-center gap-3 border-t border-border/60 px-3 py-3">
              <Skeleton className="size-[1.125rem]" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-3.5 w-3/5" />
                <Skeleton className="h-3 w-2/5" />
              </div>
              <Skeleton className="h-7 w-32" />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}
