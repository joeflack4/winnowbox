import type { RequestHandler } from "msw";

/**
 * Default MSW handlers for component tests (owner: WP6). Tests add their own with
 * `server.use(...)`. Response bodies must satisfy the types in `@/api/types`.
 */
export const handlers: RequestHandler[] = [];
