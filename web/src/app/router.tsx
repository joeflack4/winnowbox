import { createBrowserRouter, type RouteObject } from "react-router-dom";
import { NewPasswordPage, OpenRouterCallbackPage, SignupPage } from "@/features/account";
import { ActionsPage } from "@/features/actions";
import { PlansPage } from "@/features/billing";
import { ClassificationPage } from "@/features/classification";
import { FreshStartPage } from "@/features/fresh-start";
import { HelpDeskPage, HelpPage } from "@/features/help";
import { GmailCallbackPage } from "@/features/gmail-connection";
import { InboxPage } from "@/features/inbox";
import { LoginPage } from "@/features/login";
import { OwnerPage } from "@/features/owner";
import { RunsPage } from "@/features/runs";
import { SettingsPage } from "@/features/settings";
import { SkillsPage } from "@/features/skills";
import { Layout, Needs } from "./layout";

/**
 * One route per page. Each page lives in its feature folder behind a fixed export name
 * (`features/<name>/index.ts`), so a package fills in its own folder without editing this file.
 * `ThreadPanel`, `BulkBar` and `JobPanel` are not pages: the inbox page mounts them.
 */
export const routes: RouteObject[] = [
  { path: "/login", element: <LoginPage /> },
  { path: "/signup", element: <SignupPage /> },
  { path: "/password", element: <NewPasswordPage /> },
  { path: "/gmail/callback", element: <GmailCallbackPage /> },
  { path: "/ai/openrouter/callback", element: <OpenRouterCallbackPage /> },
  {
    element: <Layout />,
    children: [
      {
        element: <Needs feature="inbox" />,
        children: [
          { path: "/", element: <InboxPage /> },
          { path: "/actions", element: <ActionsPage /> },
          { path: "/skills", element: <SkillsPage /> },
          { path: "/runs", element: <RunsPage /> },
          { path: "/classification", element: <ClassificationPage /> },
        ],
      },
      { element: <Needs feature="fresh_start" />, children: [{ path: "/fresh-start", element: <FreshStartPage /> }] },
      { path: "/settings", element: <SettingsPage /> },
      { path: "/plans", element: <PlansPage /> },
      { path: "/owner", element: <OwnerPage /> },
      { path: "/help", element: <HelpPage /> },
      { path: "/help/:slug", element: <HelpPage /> },
      { path: "/help/:slug/:anchor", element: <HelpPage /> },
      { path: "/help-desk", element: <HelpDeskPage /> },
    ],
  },
];

export const router = createBrowserRouter(routes);
