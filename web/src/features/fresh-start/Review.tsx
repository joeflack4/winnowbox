import { ChevronRight } from "lucide-react";
import { useId, useMemo, useState, type ReactNode } from "react";
import type { Approval, FreshStartOverview, FreshStartRun, Proposal, ProposalBands, ProposalGroup } from "@/api/models";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Menu, MenuContent, MenuItem, MenuTrigger } from "@/components/ui/menu";
import { Progress } from "@/components/ui/progress";
import { formatRowDate } from "@/features/inbox/format";
import { Switch } from "@/features/settings/Switch";
import { cn } from "@/lib/cn";
import { fetchAllProposals, useAllWaiting, useApprovals, useDecider, useProposals, useReadText, type Decider } from "./hooks";
import { approveSentence, ARCHIVED_TOO, GIVES_ORDERS, isReading, leftOut, plural, senderName, SURE } from "./words";

interface LabelOption {
  name: string;
  isNew: boolean;
}

const NewOrOwn = ({ isNew }: { isNew: boolean }) => <Badge tone={isNew ? "accent" : "ok"}>{isNew ? "New label" : "Your label"}</Badge>;

/** The person's labels, then the ones this run could create. */
function labelOptions(overview: FreshStartOverview, groups: readonly ProposalGroup[]): LabelOption[] {
  const found = new Map<string, LabelOption>();
  const add = (name: string, isNew: boolean) => {
    if (!found.has(name.toLowerCase())) found.set(name.toLowerCase(), { name, isNew });
  };
  for (const name of overview.existing_labels) add(name, false);
  for (const group of groups) add(group.label, group.is_new_label);
  for (const preset of overview.presets) if (!preset.existing_label) add(preset.name, true);
  return [...found.values()];
}

interface RowContext {
  runId: string;
  decider: Decider;
  options: readonly LabelOption[];
  /** Approving also takes the email out of the inbox. */
  archive: boolean;
}

function LabelMenu({ proposal, subject, text, context }: { proposal: Proposal; subject: string; text: string; context: RowContext }) {
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button size="sm" disabled={context.decider.busy} aria-label={`${text} for ${subject}`}>
          {text}
        </Button>
      </MenuTrigger>
      <MenuContent className="max-h-72 overflow-y-auto">
        <p className="px-2.5 py-1 text-xs text-muted">Adds it right away{context.archive ? " and archives" : ""}</p>
        {context.options
          .filter((option) => option.name !== proposal.label)
          .map((option) => (
            <MenuItem
              key={option.name}
              hint={option.isNew ? "New label" : "Your label"}
              onSelect={() => void context.decider.decide([proposal.id], "approve", { label: option.name, checked: true })}
            >
              {option.name}
            </MenuItem>
          ))}
      </MenuContent>
    </Menu>
  );
}

/** "Show the text that was read", for emails that pass 2 read. */
function ReadText({ proposal, subject, runId }: { proposal: Proposal; subject: string; runId: string }) {
  const [open, setOpen] = useState(false);
  const query = useReadText(runId, proposal.id, open);
  const boxId = useId();
  return (
    <div className="basis-full">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={boxId}
        aria-label={`${open ? "Hide" : "Show"} the text that was read: ${subject}`}
        onClick={() => setOpen(!open)}
        className="text-xs font-medium text-accent hover:underline"
      >
        {open ? "Hide" : "Show"} the text that was read
      </button>
      {open ? (
        <div id={boxId} className="mt-1.5 rounded-lg border border-border bg-surface-3 px-3 py-2">
          {query.isError ? (
            <p role="alert" className="text-xs text-danger">
              Couldn&rsquo;t read it from the mailbox.
            </p>
          ) : !query.data ? (
            <p role="status" className="text-xs text-muted">
              Loading&hellip;
            </p>
          ) : (
            <>
              {/* Focusable so that the keyboard can scroll it. */}
              {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
              <p tabIndex={0} className="max-h-48 overflow-y-auto text-xs break-words whitespace-pre-wrap text-text">
                {query.data.text || "The message had no text."}
              </p>
              <p className="mt-1.5 text-xs text-muted">This is what the AI was given. It isn&rsquo;t saved: it was just read from your mailbox again.</p>
            </>
          )}
        </div>
      ) : null}
    </div>
  );
}

/** One suggestion: the email, how sure it is, and approve, change or reject. */
function Row({ proposal, context, showLabel }: { proposal: Proposal; context: RowContext; showLabel?: boolean }) {
  const { decider } = context;
  const sender = senderName(proposal.sender);
  const error = decider.errors.get(proposal.id) ?? (proposal.status === "failed" ? "It couldn't be added." : null);
  const subject = proposal.subject.trim() || "(no subject)";
  const approve = proposal.status === "failed" ? "Try again" : "Approve";
  return (
    <li data-testid="proposal" className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border/60 px-3 py-2.5 last:border-b-0">
      <div className="min-w-0 flex-1 basis-60">
        <p className="truncate font-medium text-text">{subject}</p>
        <p className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
          <span className="max-w-[16rem] truncate" title={sender.address}>
            {sender.name}
          </span>
          <span aria-hidden>·</span>
          <time dateTime={proposal.date} className="tabular-nums">
            {formatRowDate(proposal.date)}
          </time>
          {proposal.confidence && proposal.label ? (
            <>
              <span aria-hidden>·</span>
              <span className={cn(proposal.confidence === "high" && "text-ok", proposal.confidence === "low" && "text-warn")}>{SURE[proposal.confidence]}</span>
            </>
          ) : null}
          {proposal.read === "bodies" ? (
            <>
              <span aria-hidden>·</span>
              <span>Read the text</span>
            </>
          ) : null}
          {proposal.by_header ? (
            <>
              <span aria-hidden>·</span>
              <span>Has an unsubscribe link</span>
            </>
          ) : null}
          {proposal.learned ? (
            <>
              <span aria-hidden>·</span>
              <span>Changed after your choice</span>
            </>
          ) : null}
          {showLabel && proposal.label ? (
            <>
              <span className="font-medium text-ai">?{proposal.label}</span>
              <NewOrOwn isNew={proposal.is_new_label} />
            </>
          ) : null}
        </p>
        {proposal.suspicious ? <p className="mt-1 text-xs font-medium text-warn">{GIVES_ORDERS}</p> : null}
        {error ? <p className="mt-1 text-xs text-danger">{error}</p> : null}
      </div>
      <div className="ml-auto flex flex-wrap items-center gap-1.5">
        {proposal.label ? (
          <Button size="sm" variant="primary" disabled={decider.busy} aria-label={`${approve}: ${subject}`} onClick={() => void decider.decide([proposal.id], "approve", { checked: true })}>
            {approve}
          </Button>
        ) : null}
        <LabelMenu proposal={proposal} subject={subject} text={proposal.label ? "Change label" : "Choose label"} context={context} />
        <Button size="sm" variant="ghost" disabled={decider.busy} aria-label={`Reject: ${subject}`} onClick={() => void decider.decide([proposal.id], "reject")}>
          Reject
        </Button>
      </div>
      {proposal.read === "bodies" ? <ReadText proposal={proposal} subject={subject} runId={context.runId} /> : null}
    </li>
  );
}

/** A collapsible group, drawn like the inbox's AI sections. */
function Group({
  title,
  ai,
  badge,
  count,
  action,
  note,
  children,
}: {
  title: string;
  ai?: boolean;
  badge?: ReactNode;
  count: number;
  action?: ReactNode;
  note?: ReactNode;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(true);
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className={cn("overflow-hidden rounded-2xl border border-border bg-surface/90", ai && "border-l-2 border-l-ai/60")}>
      <div className="flex flex-wrap items-center gap-x-2 sm:flex-nowrap sm:pr-3">
        {/* On a phone the button goes on its own line, so a long label name keeps its room. */}
        <h2 id={headingId} className="m-0 min-w-0 flex-1 basis-full sm:basis-0">
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex w-full items-center gap-2 px-3 py-2.5 text-left">
            <ChevronRight aria-hidden className={cn("size-4 shrink-0 text-muted transition-transform duration-200", open && "rotate-90")} />
            <span className={cn("min-w-0 font-serif text-[0.9375rem] font-semibold tracking-tight break-words", ai ? "text-ai" : "text-text")}>{title}</span>
            {badge}
            <span className="ml-auto rounded-full bg-surface-3 px-2 py-0.5 text-xs font-medium whitespace-nowrap text-muted tabular-nums" aria-label={plural(count)}>
              {count}
            </span>
          </button>
        </h2>
        {action ? <div className="ml-auto max-sm:px-3 max-sm:pb-2">{action}</div> : null}
      </div>
      {open ? (
        <div className="border-t border-border/70">
          {note ? <p className="border-b border-border/60 px-3 py-1.5 text-xs text-muted">{note}</p> : null}
          {children}
        </div>
      ) : null}
    </section>
  );
}

function ShowMore({ query }: { query: ReturnType<typeof useProposals> }) {
  if (!query.hasNextPage) return null;
  return (
    <div className="px-3 py-2">
      <Button size="sm" loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
        Show more
      </Button>
    </div>
  );
}

interface Asking {
  title: string;
  description: string;
  confirm?: string;
  run: () => void;
}

const withArchive = (text: string, archive: boolean) => (archive ? `${text} ${ARCHIVED_TOO}` : text);

function LabelGroup({ runId, group, context, ask }: { runId: string; group: ProposalGroup; context: RowContext; ask: (question: Asking) => void }) {
  const query = useProposals(runId, "proposed", group.label);
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  const inBulk = group.count - group.flagged;
  const note = group.is_new_label ? `Approving creates the label ${group.label}.` : `Approving adds your label ${group.label}.`;
  return (
    <Group
      title={`?${group.label}`}
      ai
      badge={<NewOrOwn isNew={group.is_new_label} />}
      count={group.count}
      note={group.flagged ? `${note} ${leftOut(group.flagged)}` : note}
      action={
        inBulk === 0 ? undefined : <Button
          size="sm"
          disabled={context.decider.busy}
          aria-label={`Approve all: ${group.label}`}
          onClick={() =>
            ask({
              title: `Approve all for ${group.label}?`,
              description: withArchive([approveSentence(group.label, group.is_new_label, inBulk), group.flagged ? leftOut(group.flagged) : ""].join(" ").trim(), context.archive),
              run: () =>
                void context.decider.decide(async () => (await fetchAllProposals(runId, "proposed", group.label)).filter((p) => !p.suspicious).map((p) => p.id), "approve"),
            })
          }
        >
          Approve all
        </Button>
      }
    >
      <ul>
        {items.map((proposal) => (
          <Row key={proposal.id} proposal={proposal} context={context} />
        ))}
      </ul>
      <ShowMore query={query} />
    </Group>
  );
}

/** "Everything from this sender goes to <label>". */
function SenderMenu({ name, items, context, ask }: { name: string; items: readonly Proposal[]; context: RowContext; ask: (question: Asking) => void }) {
  const open = items.filter((p) => !p.suspicious);
  const flagged = items.length - open.length;
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button size="sm" variant="ghost" disabled={context.decider.busy} aria-label={`Everything from ${name} goes to`}>
          All go to&hellip;
        </Button>
      </MenuTrigger>
      <MenuContent className="max-h-72 overflow-y-auto">
        {context.options.map((option) => (
          <MenuItem
            key={option.name}
            hint={option.isNew ? "New label" : "Your label"}
            onSelect={() =>
              ask({
                title: `Everything from ${name} goes to ${option.name}?`,
                description: withArchive(
                  [approveSentence(option.name, option.isNew, open.length), flagged ? leftOut(flagged) : ""].join(" ").trim(),
                  context.archive,
                ),
                confirm: "Label them all",
                run: () => void context.decider.decideSender(open[0]!.id, option.name),
              })
            }
          >
            {option.name}
          </MenuItem>
        ))}
      </MenuContent>
    </Menu>
  );
}

/** Everything that waits for a decision, suggested or unclear, one group for each sender. */
function BySender({ runId, context, ask }: { runId: string; context: RowContext; ask: (question: Asking) => void }) {
  const waiting = useAllWaiting(runId, "proposed");
  const unclear = useAllWaiting(runId, "unclear");
  const senders = useMemo(() => {
    const found = new Map<string, Proposal[]>();
    for (const proposal of [...(waiting.data ?? []), ...(unclear.data ?? [])]) {
      const key = proposal.sender_key || proposal.id;
      found.set(key, [...(found.get(key) ?? []), proposal]);
    }
    return [...found.entries()].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  }, [waiting.data, unclear.data]);

  if (waiting.isError || unclear.isError) {
    return (
      <p role="alert" className="text-sm text-danger">
        Couldn&rsquo;t load the suggestions.
      </p>
    );
  }
  if (!waiting.data || !unclear.data) {
    return (
      <p role="status" className="text-sm text-muted">
        Loading&hellip;
      </p>
    );
  }
  return senders.map(([key, items]) => {
    const name = senderName(items[0]!.sender).name;
    const inBulk = items.filter((p) => !p.suspicious && p.label);
    const flagged = items.filter((p) => p.suspicious).length;
    const fresh = [...new Set(inBulk.filter((p) => p.is_new_label).map((p) => p.label))];
    return (
      <Group
        key={key}
        title={name}
        count={items.length}
        note={flagged ? leftOut(flagged) : undefined}
        action={
          flagged === items.length ? undefined : (
            <div className="flex flex-wrap items-center gap-1.5">
              {inBulk.length === 0 ? null : (
                <Button
                  size="sm"
                  disabled={context.decider.busy}
                  aria-label={`Approve all from ${name}`}
                  onClick={() =>
                    ask({
                      title: `Approve all from ${name}?`,
                      description: withArchive(
                        `Adds the suggested labels to ${plural(inBulk.length)}.${fresh.length ? ` Creates ${fresh.length === 1 ? "the label" : "the labels"} ${fresh.join(", ")}.` : ""}${flagged ? ` ${leftOut(flagged)}` : ""}`,
                        context.archive,
                      ),
                      run: () => void context.decider.decide(inBulk.map((p) => p.id), "approve"),
                    })
                  }
                >
                  Approve all
                </Button>
              )}
              <SenderMenu name={name} items={items} context={context} ask={ask} />
            </div>
          )
        }
      >
        <ul>
          {items.map((proposal) => (
            <Row key={proposal.id} proposal={proposal} context={context} showLabel />
          ))}
        </ul>
      </Group>
    );
  });
}

/** How sure the suggestions are, and one button for the surest ones. */
function Bands({ runId, bands, groups, context, ask }: { runId: string; bands: ProposalBands; groups: readonly ProposalGroup[]; context: RowContext; ask: (question: Asking) => void }) {
  const sure = bands.high - bands.high_flagged;
  const fresh = groups.filter((g) => g.is_new_label && g.high_confidence > 0).map((g) => g.label);
  return (
    <section aria-label="How sure the suggestions are" className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-2xl border border-border bg-surface/90 px-3 py-2.5">
      <p className="text-sm text-muted tabular-nums">
        <span className="text-ok">Sure {bands.high}</span> &middot; <span className="text-text">Fairly sure {bands.medium}</span> &middot; <span className="text-warn">Unsure {bands.low}</span>
      </p>
      {sure > 0 ? (
        <Button
          size="sm"
          variant="primary"
          className="ml-auto"
          disabled={context.decider.busy}
          onClick={() =>
            ask({
              title: `Approve the ${plural(sure, "sure suggestion")}?`,
              description: withArchive(
                [
                  `Adds the suggested label to ${plural(sure)}.`,
                  fresh.length ? `New labels it may create: ${fresh.join(", ")}.` : "",
                  bands.high_flagged ? leftOut(bands.high_flagged) : "",
                ]
                  .filter(Boolean)
                  .join(" "),
                context.archive,
              ),
              confirm: "Approve them",
              run: () =>
                void context.decider.decide(async () => (await fetchAllProposals(runId, "proposed")).filter((p) => p.confidence === "high" && !p.suspicious).map((p) => p.id), "approve"),
            })
          }
        >
          Approve the sure ones ({sure})
        </Button>
      ) : null}
    </section>
  );
}

/** What was approved, and undoing one approval as a whole. */
function Approvals({ runId, context, ask }: { runId: string; context: RowContext; ask: (question: Asking) => void }) {
  const approvals = useApprovals(runId).data?.items ?? [];
  if (approvals.length === 0) return null;
  return (
    <Group title="Approved" count={approvals.reduce((n, a) => n + a.emails, 0)} note="Undo takes back what that approval changed. It is here until you start another run.">
      <ul>
        {approvals.map((approval) => (
          <ApprovalRow key={approval.id} approval={approval} context={context} ask={ask} />
        ))}
      </ul>
    </Group>
  );
}

function ApprovalRow({ approval, context, ask }: { approval: Approval; context: RowContext; ask: (question: Asking) => void }) {
  const names = approval.labels.join(", ");
  const time = formatRowDate(approval.created_at);
  return (
    <li data-testid="approval" className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border/60 px-3 py-2.5 last:border-b-0">
      <p className="min-w-0 flex-1 basis-60 text-sm break-words text-text">
        {plural(approval.emails)} &rarr; {names}
        <span className="ml-2 text-xs text-muted">
          {approval.archived ? `${approval.archived} archived · ` : ""}
          {time}
        </span>
      </p>
      <Button
        size="sm"
        className="ml-auto"
        disabled={context.decider.busy}
        aria-label={`Undo: ${plural(approval.emails)}, ${names}`}
        onClick={() =>
          ask({
            title: "Undo this approval?",
            description: `Takes the label off ${plural(approval.emails)} (${names})${approval.archived ? ` and puts ${approval.archived} back in your inbox` : ""}. No label is deleted.${approval.archived ? " Undo brings back the whole conversation." : ""}`,
            confirm: "Undo",
            run: () => void context.decider.undo(approval.id),
          })
        }
      >
        Undo
      </Button>
    </li>
  );
}

/** Unclear emails, and ones that could not be labelled: a plain list of their own. */
function Plain({ title, note, query, count, context }: { title: string; note: string; query: ReturnType<typeof useProposals>; count?: number; context: RowContext }) {
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  if (items.length === 0) return null;
  return (
    <Group title={title} count={Math.max(count ?? 0, items.length)} note={note}>
      <ul>
        {items.map((proposal) => (
          <Row key={proposal.id} proposal={proposal} context={context} showLabel={proposal.status === "failed"} />
        ))}
      </ul>
      <ShowMore query={query} />
    </Group>
  );
}

/** The suggestions waiting for a decision, grouped by label or by sender. */
export function Review({ run, overview }: { run: FreshStartRun; overview: FreshStartOverview }) {
  const waiting = useProposals(run.id, "proposed");
  const unclear = useProposals(run.id, "unclear");
  const failed = useProposals(run.id, "failed");
  // Off unless the person switches it on, each time they open the page.
  const [archive, setArchive] = useState(false);
  const decider = useDecider(run.id, archive);
  const [bySender, setBySender] = useState(false);
  const [asking, setAsking] = useState<Asking | null>(null);
  const switchId = useId();
  const archiveId = useId();

  const first = waiting.data?.pages[0];
  const groups = first?.groups ?? [];
  const context: RowContext = { runId: run.id, decider, options: labelOptions(overview, groups), archive };
  const waitingAny = groups.length > 0 || Boolean(unclear.data?.pages[0]?.items.length);
  const nothing = first && groups.length === 0 && !unclear.data?.pages[0]?.items.length && !failed.data?.pages[0]?.items.length;

  if (waiting.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-danger">
        Couldn&rsquo;t load the suggestions.
        <Button size="sm" onClick={() => void waiting.refetch()}>
          Try again
        </Button>
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {waitingAny ? (
        <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
          <div className="flex items-center gap-3">
            <Switch checked={bySender} onCheckedChange={setBySender} labelledBy={switchId} />
            <p id={switchId} className="text-sm text-text">
              Group by sender
            </p>
          </div>
          <div className="flex items-center gap-3">
            <Switch checked={archive} onCheckedChange={setArchive} labelledBy={archiveId} disabled={decider.busy} />
            <p id={archiveId} className="text-sm text-text">
              Archive after labelling
            </p>
          </div>
        </div>
      ) : null}
      {first && groups.length > 0 ? <Bands runId={run.id} bands={first.bands} groups={groups} context={context} ask={setAsking} /> : null}
      {decider.progress ? (
        <div>
          <Progress label="Approval progress" done={decider.progress.done} total={decider.progress.total} className="h-1.5" />
          <p role="status" className="mt-1 text-xs text-muted tabular-nums">
            {decider.progress.done} of {decider.progress.total} done
          </p>
        </div>
      ) : null}
      {bySender ? (
        <BySender runId={run.id} context={context} ask={setAsking} />
      ) : (
        groups.map((group) => <LabelGroup key={group.label} runId={run.id} group={group} context={context} ask={setAsking} />)
      )}
      {bySender ? null : <Plain title="Unclear" note="No label fits for sure. Choose one, or reject to leave the email alone." query={unclear} count={run.unclear} context={context} />}
      <Plain title="Couldn't label" note="These were not changed." query={failed} context={context} />
      <Approvals runId={run.id} context={context} ask={setAsking} />
      {nothing && !isReading(run) && run.total > 0 ? <p className="text-center text-sm text-muted">Nothing left to review.</p> : null}
      <ConfirmDialog
        open={asking !== null}
        onOpenChange={(open) => !open && setAsking(null)}
        title={asking?.title ?? ""}
        description={asking?.description ?? ""}
        confirmLabel={asking?.confirm ?? "Approve all"}
        tone="primary"
        onConfirm={() => {
          asking?.run();
          setAsking(null);
        }}
      />
    </div>
  );
}
