import type { components } from "./types";

/** Short names for the wire types. Never hand-write a wire type: add an alias here instead. */
type S = components["schemas"];

export type BillingInfo = S["BillingInfo"];
export type Plan = S["Plan"];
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
export type RunsStarted = S["RunsStarted"];
export type JobArgs = S["JobArgs"];
export type Posting = S["Posting"];
export type PipelineStep = S["PipelineStep"];
export type SkillList = S["SkillList"];
export type Settings = S["Settings"];
export type SettingsPatch = S["SettingsPatch"];
export type Classification = S["Classification"];
export type ClassificationInput = S["ClassificationInput"];
