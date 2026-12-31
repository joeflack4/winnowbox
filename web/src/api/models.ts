import type { components } from "./types";

/** Short names for the wire types. Never hand-write a wire type: add an alias here instead. */
type S = components["schemas"];

export type AiHosted = S["AiHosted"];
export type AiHostedRequest = S["AiHostedRequest"];
export type BillingInfo = S["BillingInfo"];
export type Plan = S["Plan"];
export type OwnerAccount = S["OwnerAccount"];
export type OwnerAccountState = S["OwnerAccountState"];
export type OwnerAccounts = S["OwnerAccounts"];
export type ErrorCode = S["ErrorCode"];
export type SessionInfo = S["SessionInfo"];
export type Status = S["Status"];
export type Inbox = S["Inbox"];
export type InboxPatch = S["InboxPatch"];
export type Label = S["Label"];
export type Section = S["Section"];
export type SectionKind = S["SectionKind"];
export type ThreadSummary = S["ThreadSummary"];
export type ThreadDetail = S["ThreadDetail"];
export type ThreadMessage = S["ThreadMessage"];
export type FormattedBody = S["FormattedBody"];
export type ThreadResult = S["ThreadResult"];
export type ThreadChanges = S["ThreadChanges"];
export type SendResult = S["SendResult"];
export type SyncProgress = S["SyncProgress"];
export type Action = S["Action"];
export type ActionInput = S["ActionInput"];
export type ActionPatch = S["ActionPatch"];
export type ActionHandler = S["ActionHandler"];
export type Visibility = S["Visibility"];
export type Run = S["Run"];
export type RunSummary = S["RunSummary"];
export type RunStatus = S["RunStatus"];
export type RunsStarted = S["RunsStarted"] & {
  /** Set by the page, not the server: the error that stopped a click which takes several requests. */
  stopped?: string;
  /** Set by the page: emails a shared call left out because one gives orders to an AI. */
  left_out?: string[];
  /** A model on this computer was given email that gives orders (``LocalJob.apart``). */
  apart?: boolean;
};
export type JobArgs = S["JobArgs"];
export type Posting = S["Posting"];
export type PipelineStep = S["PipelineStep"];
export type SkillList = S["SkillList"];
export type Settings = S["Settings"];
export type SettingsPatch = S["SettingsPatch"];
export type Classification = S["Classification"];
export type ClassificationInput = S["ClassificationInput"];
export type AccountUser = S["AccountUser"];
export type GmailConnection = S["GmailConnection"];
export type Feature = AccountUser["features"][number];
export type PublicConfig = S["PublicConfig"];
export type AiSettings = S["AiSettings"];
export type AiProvider = S["AiProvider"];
export type AiConnection = S["AiConnection"];
export type AiTestResult = S["AiTestResult"];
export type FreshStartOverview = S["FreshStartOverview"];
export type FreshStartRun = S["FreshStartRun"];
export type FreshStartRunRequest = S["FreshStartRunRequest"];
export type PauseReason = NonNullable<FreshStartRun["pause_reason"]>;
export type PresetLabel = S["PresetLabel"];
export type Proposal = S["Proposal"];
export type ProposalGroup = S["ProposalGroup"];
export type ProposalText = S["ProposalText"];
export type ProposalPage = S["ProposalPage"];
export type ProposalBands = S["ProposalBands"];
export type Approval = S["Approval"];
export type ApprovalList = S["ApprovalList"];
export type UndoResult = S["UndoResult"];
export type ProposalStatus = S["ProposalStatus"];
export type DecideResult = S["DecideResult"];
