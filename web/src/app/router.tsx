import { createBrowserRouter, type RouteObject } from "react-router-dom";
import { ActionsPage } from "@/features/actions";
import { PlansPage } from "@/features/billing";
import { ClassificationPage } from "@/features/classification";
import { InboxPage } from "@/features/inbox";
import { LoginPage } from "@/features/login";
import { RunsPage } from "@/features/runs";
import { SettingsPage } from "@/features/settings";
import { Layout } from "./layout";

/**
 * One route per page. Each page lives in its feature folder behind a fixed export name
 * (`features/<name>/index.ts`), so a package fills in its own folder without editing this file.
 * `ThreadPanel`, `BulkBar` and `JobPanel` are not pages: the inbox page mounts them.
 */
export const routes: RouteObject[] = [
  { path: "/login", element: <LoginPage /> },
  {
    element: <Layout />,
    children: [
      { path: "/", element: <InboxPage /> },
      { path: "/actions", element: <ActionsPage /> },
      { path: "/runs", element: <RunsPage /> },
      { path: "/classification", element: <ClassificationPage /> },
      { path: "/settings", element: <SettingsPage /> },
      { path: "/plans", element: <PlansPage /> },
    ],
  },
];

export const router = createBrowserRouter(routes);
