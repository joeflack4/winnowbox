/**
 * GENERATED from docs/api/openapi.yaml by `npm run gen:api`. Do not edit by hand.
 * Change the YAML (with the lead's sign-off) and regenerate.
 */

export type paths = {
    "/api/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Liveness check. No session. Touches nothing. */
        get: operations["getHealth"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/login": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Sign in with email and password.
         * @description Origin check only. Failed tries in 15 minutes are limited to 5 per address, and 10 per email from addresses that never signed in to it.
         */
        post: operations["login"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/logout": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Sign out and clear the cookie. */
        post: operations["logout"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/public-config": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** What the sign-in page needs to know. No session. */
        get: operations["getPublicConfig"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/auth/google/start": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Send the browser to Google to sign in. A page load, not a fetch.
         * @description Only when `google_sign_in` is true in `GET /api/public-config`; otherwise 404. Asks Google for
         *     `openid email profile` (authorisation code flow with PKCE). Sets a cookie for the callback
         *     (`__Host-winnowbox_google`: HttpOnly, Secure, SameSite=Lax, 10 minutes).
         */
        get: operations["startGoogleSignIn"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/auth/google/callback": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Where Google sends the browser back. Signs in, or makes an account while sign-ups are open.
         * @description Not called by the app. An account that has this Google identity signs in. A new one gets an account, with
         *     both features and no password, only while sign-ups are open. An address that already has an account is
         *     never linked by its address alone: the answer is then a page that says to sign in with the password.
         *     Tries are counted with the sign-in limits. Any failure redirects to `/login?error=google`, without the reason.
         */
        get: operations["finishGoogleSignIn"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/signup": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Make an account and sign in.
         * @description Origin check only. 403 `signups_closed` or `bot_check_failed`, 409 `email_taken`. At most 5 tries an hour per
         *     address and 100 a day overall. When `turnstile_site_key` in `GET /api/public-config` is set, `turnstile_token`
         *     must be a token from that Cloudflare Turnstile widget; otherwise it is ignored.
         */
        post: operations["signup"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/owner/accounts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The accounts and their use. The owner only; everyone else, signed in or not, gets 404. */
        get: operations["listAccounts"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/owner/accounts/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /**
         * Switch an account off or on. The owner only; everyone else gets 404.
         * @description Off ends the account's sessions and blocks sign-in. Nothing is deleted. 422 for the owner's own account.
         */
        patch: operations["switchAccount"];
        trace?: never;
    };
    "/api/account": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Choose which parts of the app to use. */
        patch: operations["updateAccount"];
        trace?: never;
    };
    "/api/gmail/connection": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * The person's own Gmail, if they connected it.
         * @description `available` is false for the owner, whose mailbox is part of the deployment, and when the feature is off.
         */
        get: operations["getGmailConnection"];
        put?: never;
        post?: never;
        /**
         * Revoke the token at Google and delete it here.
         * @description CSRF token and Origin, no idempotency key. `revoked` is false when Google could not be reached; the copy here is deleted all the same.
         */
        delete: operations["deleteGmailConnection"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/gmail/connection/different-mailbox": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * The owner says what to do with saved data when their key is for another address.
         * @description CSRF token and Origin, no idempotency key. 409 `already_answered` when no question is open, and nothing changes. 404 for everyone but the owner of a real mailbox.
         */
        post: operations["answerDifferentGmailMailbox"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/gmail/connection/start": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Begin connecting a Gmail account (OAuth 2.0, authorization code with PKCE).
         * @description CSRF token and Origin, no idempotency key. Send the browser to `url`. Google sends it back to the page `/gmail/callback`.
         */
        post: operations["startGmailConnection"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/gmail/connection/finish": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Hand over what Google sent the browser back with.
         * @description CSRF token and Origin, no idempotency key: a state works once, for ten minutes, and only for the person who started. 400 `gmail_connect_refused`, `gmail_connect_expired` or `gmail_permission_missing`, 409 `gmail_in_use`, 502 `gmail_unavailable`.
         */
        post: operations["finishGmailConnection"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/account/export": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * A copy of everything stored for this account, as a file.
         * @description Every row of the account that the database holds, without secrets or their hashes. Nothing is read from Gmail.
         */
        get: operations["exportAccount"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/account/delete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Delete this account and everything of it, for good.
         * @description CSRF token and Origin, no idempotency key. Needs `password`, or `confirm_email` for an account without one. 403 `account_protected` for the owner, 403 `invalid_credentials` for a wrong password, 409 `plan_active` while a paid plan renews.
         */
        post: operations["deleteAccount"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/account/password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Change the password, and end every other session.
         * @description CSRF token and Origin, no idempotency key. 403 `invalid_credentials` when the current password is wrong.
         */
        post: operations["changePassword"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/session": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The current session. 401 when signed out, which is how the app knows to show the login page. */
        get: operations["getSession"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Connection status for Gmail, the runner and sync. */
        get: operations["getStatus"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/inbox": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * The inbox as last synced. Reads only the cache; never calls Gmail except for `organize_text` of copy-stage threads.
         * @description When Gmail is `not_connected` or `disconnected` this still answers 200 with an empty
         *     inbox (`synced_at` null, `complete` false, no labels, sections or threads). The
         *     client reads `GET /api/status` for the reason and never shows fake data.
         *     Answers 409 `mail_not_loaded` when the server has just started and keeps no lasting copy: sync with the
         *     `checkpoint` first. The routes that change emails or start runs on them answer the same, before any change.
         */
        get: operations["getInbox"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/sync": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Sync with Gmail in a bounded chunk (about 20 seconds of work at most).
         * @description Answers 200 with the inbox when the sync is complete, or 202 with the progress when more
         *     chunks are needed. The client repeats the same request (with a new idempotency key) until it gets 200.
         *     Answers 502 `gmail_unavailable` when Gmail is not connected, and 409 `mail_not_loaded` when it needs a
         *     `checkpoint` (or `full`) to start from.
         *     A mailbox the person connected themselves and whose access has ended answers 409 `gmail_unavailable`.
         */
        post: operations["syncInbox"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/threads/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Open a thread. Message text is read from Gmail now and not stored. */
        get: operations["getThread"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/messages/{id}/formatted": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One message's formatted text, read from Gmail now. `images=true` is the Show images button. */
        get: operations["getFormattedMessage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/image-senders": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Always show pictures from one sender, or stop.
         * @description Stored per person. Pictures are shown without asking only when the message also passed DMARC, by
         *     Gmail's own `Authentication-Results`, for the sender's domain.
         */
        post: operations["setImageSender"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/mail-image": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * One picture of a shown message.
         * @description `t` is made only by the server, encrypted and tied to the signed-in person: it names an image part of
         *     their own mail, or an address found in it, which the server then fetches (public addresses only,
         *     raster images only, no cookies or referrer).
         */
        get: operations["getMailImage"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/threads/labels": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Add and remove labels on threads (label IDs).
         * @description Per thread, one Gmail modify call. `add` and `remove` are Gmail label IDs. The AI prefix is
         *     reserved: a request that adds or removes an AI label is refused with 422 `label_reserved`
         *     (only classify and Confirm change AI labels).
         */
        post: operations["changeThreadLabels"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/threads/move": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Replace the groupable labels of threads with one label.
         * @description Removes every groupable label (base and AI) the thread has, then adds `label_id`, in one
         *     modify call per thread. `label_id` must be a groupable base label.
         */
        post: operations["moveThreads"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/threads/confirm": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Confirm classification (remove `?x`, add `x`) in one Gmail call per thread.
         * @description Result status per item: `ok`, `already_confirmed`, `not_applicable` (the AI label was
         *     already gone and the base label absent), or `failed`.
         */
        post: operations["confirmClassification"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/threads/archive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Archive threads (remove INBOX). Archived threads come back in `inbox_patch.removed_thread_ids`. */
        post: operations["archiveThreads"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/threads/trash": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Move threads to Gmail's trash. Never a permanent delete. */
        post: operations["trashThreads"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/threads/{id}/reply": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Send a plain-text reply in the thread.
         * @description Gmail's answer to the send decides the result. If it was lost and the app cannot find the
         *     sent message in the thread, the answer is 200 with `status: unknown` and nothing is resent.
         *     The same thread, recipients and text within 60 seconds is refused with 409 `duplicate_send`.
         *     The answer holds IDs and status only; the client reloads the thread to see the new message.
         */
        post: operations["replyToThread"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/threads/{id}/forward": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Forward one message of the thread as plain text. Attachments are not carried over. */
        post: operations["forwardThread"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/labels": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Gmail user labels. */
        get: operations["listLabels"];
        put?: never;
        /**
         * Create a label.
         * @description The name is trimmed, 1 to 100 characters, unique ignoring case, and may not start with the AI prefix (422 `label_reserved`).
         */
        post: operations["createLabel"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/labels/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete a label. Gmail removes it from every email. */
        delete: operations["deleteLabel"];
        options?: never;
        head?: never;
        /** Rename a label. AI labels cannot be renamed by hand (422 `label_reserved`). */
        patch: operations["renameLabel"];
        trace?: never;
    };
    "/api/actions": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Every action that is not deleted, drafts and forced ones included.
         * @description Order is the forced actions in their fixed order, then the owner's order (`position`).
         */
        get: operations["listActions"];
        put?: never;
        /** Create a skill action. It is added at the end of the owner's order. */
        post: operations["createAction"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/actions/order": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Set the owner's order.
         * @description `ids` must be exactly the IDs of all actions that are not forced and not deleted (drafts
         *     and locked ones included), in the new order. Anything else is 422 `validation_error`.
         *     The answer is the full action list in the same order as `GET /api/actions`.
         */
        put: operations["reorderActions"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/actions/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete an action (soft delete). 403 `action_locked` for locked ones. */
        delete: operations["deleteAction"];
        options?: never;
        head?: never;
        /**
         * Edit an action. 403 `action_locked` for locked ones.
         * @description A draft with no skill cannot be published (`draft: false`): 422 `validation_error`.
         */
        patch: operations["updateAction"];
        trace?: never;
    };
    "/api/actions/{id}/run": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Run an action on threads from one section.
         * @description Re-checks the request against the inbox as the server sees it now, else 422
         *     `action_not_allowed_here` and nothing starts. One thread: it must be in `section_key` and the
         *     action allowed there (`resolve_actions`). Several threads (a bulk selection may mix sections):
         *     each must be in the inbox and the action allowed in at least one section it is in now. For `apply-to-jobs`, `args` is validated (`validate_job_request`),
         *     else 422 `job_request_invalid`. More than 50 threads are split into several runs. A thread
         *     and action that already has an active run returns that run instead of starting another.
         *     Answers 202 with the runs. Only as many as the "runs at once" and hourly limits allow are fired; the
         *     rest are `queued` and fired later, so a large request is never refused for the limits;
         *     502 `runner_unavailable` when the runner is disabled or the fire request fails.
         *     Built-in actions (archive, trash, confirm, reply, forward) have their own routes and are
         *     refused here with 422 `action_not_allowed_here`.
         *
         *     Several emails may share one run, up to the action's `per_call_limit` when `together` is true, else one each;
         *     an email that seems to give orders to an AI never shares a run.
         *
         *     A library skill answered by a model is one AI call per request: `remaining` counts the emails not reached,
         *     and the client asks again (new idempotency key) for those.
         *
         *     A library skill answered by a model (`SKILLS_AI`) is not queued: the request waits for the answer and returns
         *     it in `answers` (never stored, never repeated). The whole request has about 50 seconds: if reading the emails
         *     leaves too little of it, 502 `gmail_unavailable` and the model is not asked. 429 `rate_limited` when the day's
         *     limit is used up, or when two skills are already being answered.
         */
        post: operations["runAction"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-library": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Winnowbox's own skills, what each reads and changes, and which are already buttons. */
        get: operations["getSkillLibrary"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-library/{slug}/example": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** A made-up answer about made-up mail. Reads nothing of the person's and calls no model. */
        get: operations["getSkillExample"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skill-library/{slug}/add": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add a library skill as a button. Adding it again gives back the one already there. */
        post: operations["addLibrarySkill"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/classify-all": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Classify every Uncategorized inbox thread.
         * @description Threads that match the `done` rule are archived by the app first and returned in `archived`.
         *     The rest go into runs of at most 50 threads. With nothing to classify, `runs` is empty.
         */
        post: operations["classifyAll"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Recent runs, newest first (at most 50). Time-outs are worked out when read. */
        get: operations["listRuns"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One run. */
        get: operations["getRun"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/runs/{id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Stop waiting for a run. It cannot stop the Claude session. A finished run is returned unchanged. */
        post: operations["cancelRun"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skills": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Skill names for the new-action combo box (seeded, refreshed from Claude, or typed). */
        get: operations["listSkills"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/skills/refresh": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start a `list_skills` run. */
        post: operations["refreshSkills"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/pipeline-steps": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The job pipeline steps in order (read only). The panel adds its own `fit_analysis` choice above step 1. */
        get: operations["listPipelineSteps"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/settings": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Settings. */
        get: operations["getSettings"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Change any of the editable settings. Lists are replaced whole. */
        patch: operations["updateSettings"];
        trace?: never;
    };
    "/api/classification": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Classification rules, their sync status and the text sent with each run. */
        get: operations["getClassification"];
        /** Replace the editable rules. `version` rises by one when anything changed. */
        put: operations["updateClassification"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/classification/send-to-claude": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Start a `propose_skill_update` run. The session emails the owner the proposed skill text. */
        post: operations["sendClassificationToClaude"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/classification/mark-synced": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Record that the account skill now matches `version`. */
        post: operations["markClassificationSynced"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * What the Fresh Start page needs before a run.
         * @description `unlabelled_count` counts the inbox, and stops at 3000 (which then means 3000 or more). It is
         *     null when the mailbox is not connected or did not answer in time. The rest is still answered.
         */
        get: operations["getFreshStart"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Start a run. One unfinished run per person.
         * @description Answers 409 `run_active` when the person has a run that is collecting, pass1, pass2 or paused.
         *     `presets` are the keys of the preset labels switched on. An unknown key is a 422.
         */
        post: operations["startFreshStart"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One run. */
        get: operations["getFreshStartRun"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/step": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Do the next bounded part of a run (about 20 seconds at most).
         * @description Call again (with a new idempotency key) while the status is `collecting`, `pass1` or `pass2`.
         *     A `paused` run says why in `pause_reason`; calling `step` tries to continue it. While another
         *     `step` of the same run is working, this one answers at once with the run as it is.
         */
        post: operations["stepFreshStart"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/confirm-ai": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Let the rest of a paused run go to who answers now, named by its id. */
        post: operations["confirmFreshStartAi"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Stop a run. Its suggestions stay. A finished run is returned unchanged. */
        post: operations["cancelFreshStart"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/proposals": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** A page of a run's suggestions (up to 100), newest email first. */
        get: operations["listFreshStartProposals"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/proposals/{proposal_id}/text": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The text pass 2 sent to the model for one suggestion, read from the mailbox again. */
        get: operations["readFreshStartText"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/decide": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Approve or reject suggestions. Approving adds the label in the mailbox.
         * @description Approving adds one label to each email and creates the label once if it is new. With `archive` it also
         *     takes the email out of the inbox. It never removes another label, trashes or deletes. An email that got a
         *     label meanwhile is left alone and reported `failed`. `label` replaces the suggested label, and is needed
         *     to approve an `unclear` email. Requests with the same `approval_id` are one approval, undone together.
         *     Rejecting or changing a suggestion changes the same sender's waiting ones (`reproposed`).
         */
        post: operations["decideFreshStart"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/sender": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * One label for everything waiting from the sender of one suggestion.
         * @description Approves, with `label`, the emails of this run from that sender that wait for a decision (suggested,
         *     unclear or failed), 100 a request. Emails that seem to give instructions are never included.
         */
        post: operations["decideFreshStartSender"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/approvals": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The approvals of a run that can still be undone, newest first. */
        get: operations["listFreshStartApprovals"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/fresh-start/runs/{id}/approvals/{approval_id}/undo": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Take back what one approval changed.
         * @description Removes the label the approval added and puts the emails it archived back in the inbox. Nothing else is
         *     changed and no label is deleted. The suggestions wait for a decision again. 100 emails a request.
         *     Possible for the last 10 runs: older runs and their records are removed when a new run starts.
         */
        post: operations["undoFreshStartApproval"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/ai": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The providers, what this person connected (never a key) and who answers for them. */
        get: operations["getAiSettings"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/ai/connections/{provider}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Check an API key with its provider and keep it encrypted.
         * @description No idempotency key, so nothing made from the key is kept. 400 `ai_key_refused`; 409 `ai_unavailable` (the provider can't be asked, or keys can't be stored here). The check sends no email.
         */
        put: operations["addAiKey"];
        post?: never;
        /** Delete the stored key. If it was the chosen one, nobody answers any more. */
        delete: operations["removeAiKey"];
        options?: never;
        head?: never;
        /** Choose the model of a connected provider. */
        patch: operations["changeAiModel"];
        trace?: never;
    };
    "/api/ai/connections/{provider}/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Check the key and ask the chosen model one tiny made-up question. */
        post: operations["testAiKey"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/ai/hosted": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Who reads this person's email, Winnowbox's hosted AI, its daily limit and what is used */
        get: operations["getHostedAi"];
        /**
         * Switch Winnowbox's hosted AI on (agreeing to the shown text) or off
         * @description On saves when and to which text the person agreed, and chooses the hosted AI. 409 `ai_unavailable` when it isn't offered here or the text has changed. Off takes the choice back to nobody.
         */
        put: operations["switchHostedAi"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/ai/choice": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Choose who answers: nobody, a connected provider, or a model on the person's own computer (hosted can't be chosen yet). */
        put: operations["chooseAi"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/ai/classify": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** The owner's switch: Classify on the chosen AI instead of Claude. Refused for everyone else. */
        put: operations["chooseAiForClassify"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/local-ai/jobs/{id}/answer": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** What the model on the person's computer said. Untrusted; taken once. 409 result_invalid: ask once more. */
        post: operations["answerLocalJob"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/local-ai/jobs/{id}/alive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** The model is still at work, so the job waits a little longer. */
        post: operations["keepLocalJob"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/local-ai/jobs/{id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Drop a job. A later answer is refused. */
        post: operations["cancelLocalJob"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/local-ai/fresh-start/runs/{id}/next": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** The next request for the model on the person's computer (email text, in this response only). */
        post: operations["nextLocalFreshStart"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/ai/openrouter/start": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Where to send the browser to sign in with OpenRouter (OAuth with PKCE). */
        post: operations["startOpenRouter"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/ai/openrouter/finish": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Hand over what OpenRouter sent the browser back with.
         * @description A state works once, for ten minutes, and only for the person who started. 400 `ai_sign_in_expired`.
         */
        post: operations["finishOpenRouter"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/agent/runs/{id}/result": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * The Claude session (or local runner) reports on a run.
         * @description `Authorization: Bearer AGENT_TOKEN` plus the run's one-time `nonce`. No cookie, no CSRF,
         *     no idempotency key. The app validates the payload, makes any Gmail change, and only then
         *     sets the run to `completed` (or `failed`). Status `needs_input` needs `question` and may
         *     carry `postings`. Caps: 100 items, 20,000 characters of text, 50 postings. A nonce works
         *     once. 401 for a bad token or nonce, 409 `run_not_active` when the run is not active,
         *     422 `result_invalid` when the payload does not fit the run's kind or breaks a cap.
         */
        post: operations["postRunResult"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/agent/jobs/next": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The next queued job spec for the local runner. Marks that run `running`. */
        get: operations["getNextJob"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/billing": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The plans, and the person's own. */
        get: operations["getBilling"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/billing/checkout": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** The address of Stripe's page for paying. 403 `payments_closed` when payments are off. */
        post: operations["startCheckout"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/billing/portal": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** The address of Stripe's page for changing or ending a plan. 403 `payments_closed` when payments are off. */
        post: operations["openPortal"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/billing/webhook": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** A message from Stripe. No session; the `Stripe-Signature` header proves who sent it. */
        post: operations["billingWebhook"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/test/reset": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Reset the fake mailbox, fake runner, clock, injected failures, and clear runs, idempotency keys, throttle counters; reseed settings and actions.
         * @description Test hooks exist only when `TEST_HOOKS=1`. They need no session, CSRF token or idempotency key.
         */
        post: operations["testReset"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/test/gmail/fail-next": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Make the next call of one Gmail operation raise an error, once. */
        post: operations["testGmailFailNext"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/test/gmail/add-message": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add a message to a fake thread. Creates the thread (in the inbox) when `thread_id` is unknown. */
        post: operations["testGmailAddMessage"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/test/runner/complete": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Deliver a result for a run as if the Claude session had posted it (same code path as the agent route). */
        post: operations["testRunnerComplete"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/test/hosted-ai": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Offer the hosted AI, answered by a stand-in with no network, until the next reset */
        post: operations["testHostedAi"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/test/clock": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Set the app's clock (for run time-outs and demo-runner delays). `now` null restores real time. */
        post: operations["testClock"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
};
export type webhooks = Record<string, never>;
export type components = {
    schemas: {
        /**
         * @description The closed list of error codes. Adding one needs the lead's sign-off.
         * @enum {string}
         */
        ErrorCode: "unauthorized" | "invalid_credentials" | "password_change_required" | "signups_closed" | "account_disabled" | "bot_check_failed" | "email_taken" | "account_protected" | "plan_active" | "payments_closed" | "payments_unavailable" | "csrf_failed" | "origin_not_allowed" | "not_found" | "already_answered" | "validation_error" | "idempotency_key_missing" | "idempotency_key_reused" | "idempotency_in_flight" | "rate_limited" | "fire_limit" | "label_exists" | "label_reserved" | "action_locked" | "action_not_allowed_here" | "job_request_invalid" | "duplicate_send" | "run_not_active" | "run_active" | "result_invalid" | "mail_not_loaded" | "gmail_connect_refused" | "gmail_connect_expired" | "gmail_permission_missing" | "gmail_in_use" | "gmail_unavailable" | "ai_key_refused" | "ai_unavailable" | "ai_sign_in_expired" | "runner_unavailable" | "internal_error";
        ErrorResponse: {
            error: {
                code: components["schemas"]["ErrorCode"];
                message: string;
            };
        };
        Health: {
            /** @enum {boolean} */
            ok: true;
        };
        LoginRequest: {
            email: string;
            password: string;
        };
        /**
         * @description A part of the app. `inbox` is shown as "Everyday inbox", `fresh_start` as "Fresh Start".
         * @enum {string}
         */
        Feature: "inbox" | "fresh_start";
        /**
         * @description `sample` is a mailbox of made-up emails.
         * @enum {string}
         */
        Mailbox: "gmail" | "sample" | "not_connected";
        SignupRequest: {
            email: string;
            password: string;
            features: components["schemas"]["Feature"][];
            turnstile_token?: string | null;
        };
        PasswordChange: {
            current_password: string;
            new_password: string;
        };
        AccountPatch: {
            features: components["schemas"]["Feature"][];
        };
        AccountUser: {
            email: string;
            is_owner: boolean;
            features: components["schemas"]["Feature"][];
            must_change_password: boolean;
            mailbox: components["schemas"]["Mailbox"];
            has_password: boolean;
        };
        AccountDelete: {
            password?: string | null;
            confirm_email?: string | null;
        };
        AccountExport: {
            /** Format: date-time */
            exported_at: string;
            has_password: boolean;
            tables: {
                [key: string]: {
                    [key: string]: unknown;
                }[];
            };
        };
        /**
         * @description `needs_reconnect`: Google no longer accepts the connection (it expired, or was removed there).
         * @enum {string}
         */
        GmailConnectionState: "not_connected" | "connected" | "needs_reconnect";
        GmailConnection: {
            available: boolean;
            state: components["schemas"]["GmailConnectionState"];
            address: string | null;
            /** Format: date-time */
            connected_at: string | null;
            /** @description The deployment's own mailbox. It can be disconnected here, not connected. */
            owner?: boolean;
            /** @description The owner's key is for another address than the saved data came from. */
            different_mailbox?: boolean;
        };
        GmailDifferentMailbox: {
            delete_saved: boolean;
        };
        GmailConnectionStart: {
            url: string;
        };
        /** @description What Google added to the callback address: `code`, or `error` when it was refused. */
        GmailConnectionFinish: {
            state: string;
            code?: string | null;
            error?: string | null;
        };
        GmailDisconnected: {
            revoked: boolean;
        };
        PublicConfig: {
            signups_open: boolean;
            google_sign_in: boolean;
            turnstile_site_key: string | null;
        };
        OwnerAccount: {
            /** Format: uuid */
            id: string;
            email: string;
            is_owner: boolean;
            features: components["schemas"]["Feature"][];
            /** Format: date-time */
            created_at: string;
            /** Format: date-time */
            last_sign_in_at: string | null;
            fresh_start_used: number;
            fresh_start_limit: number;
            enabled: boolean;
        };
        OwnerAccounts: {
            items: components["schemas"]["OwnerAccount"][];
            total: number;
        };
        OwnerAccountState: {
            /** Format: uuid */
            id: string;
            enabled: boolean;
        };
        OwnerAccountPatch: {
            enabled: boolean;
        };
        /** @enum {string} */
        GmailMode: "demo" | "real";
        /** @enum {string} */
        RunnerMode: "demo" | "disabled" | "routine" | "local";
        SessionInfo: {
            csrf_token: string;
            mode: {
                gmail: components["schemas"]["GmailMode"];
                runner: components["schemas"]["RunnerMode"];
            };
            app_version: string;
            /** @description Changes when the person connects another mailbox, or disconnects it (null). Drop everything shown or saved of the one before. */
            mailbox_id: string | null;
            user: components["schemas"]["AccountUser"];
        };
        /** @enum {string} */
        GmailState: "connected" | "demo" | "not_connected" | "disconnected";
        /**
         * @description `connected` (routine or local, configured), `demo`, `disabled`, `not_connected` (routine or local without its secret).
         * @enum {string}
         */
        RunnerState: "connected" | "demo" | "disabled" | "not_connected";
        /** @enum {string} */
        Delivery: "callback" | "connector";
        Status: {
            classify?: components["schemas"]["ClassifyStatus"] | null;
            gmail: {
                state: components["schemas"]["GmailState"];
            };
            runner: {
                state: components["schemas"]["RunnerState"];
                delivery: components["schemas"]["Delivery"];
            };
            sync: {
                /** Format: date-time */
                synced_at: string | null;
                complete: boolean;
            };
        };
        ClassifyStatus: {
            /**
             * @description `default`: as `runner` says. `ai`: the AI the person chose. `blocked`: neither, see `reason`.
             * @enum {string}
             */
            by: "default" | "ai" | "blocked";
            name?: string | null;
            /** @description Send it with a click, so it goes to the AI shown or nowhere. */
            ai?: string | null;
            /** @description Why Classify on chosen emails can't run. */
            reason?: string | null;
            /** @description Why Classify all can't run. */
            all_reason?: string | null;
        };
        Label: {
            id: string;
            name: string;
            /** @description Starts with the AI prefix. */
            is_ai: boolean;
            /** @description The name without the AI prefix; equals `name` for a base label. */
            base_name: string;
            /** @description False for labels excluded by the non-group prefixes and names. */
            groupable: boolean;
        };
        /** @enum {string} */
        SectionKind: "uncategorized" | "base" | "ai" | "ignored";
        Section: {
            /** @description `uncategorized`, `ignored` or the label ID. */
            key: string;
            kind: components["schemas"]["SectionKind"];
            label_id: string | null;
            title: string;
            /** @description Newest thread first. */
            thread_ids: string[];
            /** @description Resolved order for rows in this section. The first 5 are buttons. */
            action_ids: string[];
        };
        /** @enum {string} */
        OrganizeStage: "run" | "copy";
        ThreadSummary: {
            id: string;
            /** @description May be empty; the UI shows "(no subject)". */
            subject: string;
            /** @description The `From` of the newest message, as a display name or address. When the owner wrote last, see `sender_kind`. */
            sender: string;
            /** Format: date-time */
            last_date: string;
            label_ids: string[];
            /** @description Names of the thread's non-group labels, such as priorities. */
            chips: string[];
            organize_stage: components["schemas"]["OrganizeStage"];
            /** @description The sender or subject seems to give orders to an AI, so it would get a run apart. */
            orders_ai?: boolean;
            /**
             * @description Whom the row shows. `other`: someone else wrote last, show `sender`. When the owner wrote last (the
             *     `SENT` label): `you_and` shows "You, <counterpart>" (the newest other sender), `to` shows
             *     "To <counterpart>" (nobody else wrote; the first recipient), `you` shows "You" (notes to self).
             *     Absent means `other`.
             * @enum {string}
             */
            sender_kind?: "other" | "you_and" | "to" | "you";
            /** @description The address (`Name <address>` or bare) behind `you_and` and `to`; null otherwise. Header data only. */
            counterpart?: string | null;
            /** @description Present only in the copy stage. The text after the marker line, read from Gmail, never stored. */
            organize_text?: string;
        };
        Inbox: {
            /** Format: date-time */
            synced_at: string | null;
            complete: boolean;
            labels: components["schemas"]["Label"][];
            /** @description In display order, already filtered. Uncategorized is always first (even when empty) whenever Gmail is connected. */
            sections: components["schemas"]["Section"][];
            threads: {
                [key: string]: components["schemas"]["ThreadSummary"];
            };
            active_runs: components["schemas"]["RunSummary"][];
            /**
             * @description Only from `POST /api/sync`, and only when the server keeps no lasting copy of the inbox. Signed text
             *     for the browser to keep and send back when an answer says `mail_not_loaded`. The newest one counts.
             */
            checkpoint?: string | null;
        };
        /**
         * @description Apply in this order: replace `labels` and `sections` whole, upsert `threads`, drop
         *     `removed_thread_ids` from the thread map.
         */
        InboxPatch: {
            labels: components["schemas"]["Label"][];
            sections: components["schemas"]["Section"][];
            threads: {
                [key: string]: components["schemas"]["ThreadSummary"];
            };
            removed_thread_ids: string[];
        };
        SyncRequest: {
            /** @default false */
            full: boolean;
            /**
             * @description The newest `checkpoint` this browser got, or an empty text when it has none. Send it after
             *     `mail_not_loaded`: the sync starts from it, or reads the whole inbox when it can't be used.
             */
            checkpoint?: string | null;
        };
        SyncProgress: {
            progress: {
                done: number;
                total: number;
            };
        };
        Posting: {
            number: number;
            title: string;
            company?: string | null;
            url: string;
        };
        /** @description A posting as an agent reports it. `url` may be missing, null, empty or `link in email`; extra keys are ignored. */
        AgentPosting: {
            number?: number | null;
            title: string;
            company?: string | null;
            url?: string | null;
        };
        /** @description What an attached file is called. Its content is never read. */
        Attachment: {
            name: string;
            mime_type: string;
            /** @description Bytes, as Gmail reports them. */
            size: number;
        };
        ThreadMessage: {
            id: string;
            from: string;
            to: string[];
            cc: string[];
            /** Format: date-time */
            date: string;
            /** @description The message has Gmail's SENT label. */
            from_owner: boolean;
            /** @description Plain text with quoted history and signature separated out. */
            text: string;
            quoted_text: string;
            attachments: components["schemas"]["Attachment"][];
            /** @description The HTML made safe to show; null when the message has none. */
            formatted?: components["schemas"]["FormattedBody"] | null;
            /** @description The HTML was too large or too deeply nested to format. */
            formatted_skipped?: boolean;
        };
        FormattedBody: {
            /** @description Sanitized HTML. Every picture address is one of this app's own, or a data: picture. */
            html: string;
            /** @description Pictures from elsewhere that were left out. */
            blocked_images: number;
            images_shown: boolean;
            /** @description The From address, when it is clear. */
            sender: string | null;
            /** @description The person chose to always show this sender's pictures. */
            sender_allowed: boolean;
            /** @description This message passed DMARC for the sender's domain. */
            can_allow_sender: boolean;
        };
        ImageSender: {
            sender: string;
            allowed: boolean;
        };
        ReplyDefaults: {
            to: string[];
            cc: string[];
            subject: string;
        };
        ThreadDetail: components["schemas"]["ThreadSummary"] & {
            messages: components["schemas"]["ThreadMessage"][];
            reply_defaults: components["schemas"]["ReplyDefaults"];
            /** @description From the newest `Job postings:` reply in the thread; null when there is none. */
            known_postings: components["schemas"]["Posting"][] | null;
        };
        ThreadIdsRequest: {
            thread_ids: string[];
        };
        ChangeLabelsRequest: {
            thread_ids: string[];
            add: string[];
            remove: string[];
        };
        MoveRequest: {
            thread_ids: string[];
            /** @description The group label to move to. Null moves the emails to Uncategorized (every group label is removed; priority and other non-group labels stay). */
            label_id: string | null;
        };
        ConfirmItem: {
            thread_id: string;
            ai_label_id: string;
        };
        ConfirmRequest: {
            items: components["schemas"]["ConfirmItem"][];
        };
        /** @enum {string} */
        ThreadResultStatus: "ok" | "failed" | "already_confirmed" | "not_applicable";
        ThreadResult: {
            thread_id: string;
            status: components["schemas"]["ThreadResultStatus"];
            /** @description Short text, set when status is failed. */
            error?: string;
            thread?: components["schemas"]["ThreadSummary"];
        };
        ThreadChanges: {
            results: components["schemas"]["ThreadResult"][];
            inbox_patch: components["schemas"]["InboxPatch"];
        };
        ReplyRequest: {
            to: string[];
            cc: string[];
            text: string;
            in_reply_to_message_id: string;
        };
        ForwardRequest: {
            to: string[];
            cc: string[];
            /** @description The owner's own words; may be empty. */
            text: string;
            message_id: string;
        };
        /** @enum {string} */
        SendStatus: "sent" | "unknown";
        SendResult: {
            status: components["schemas"]["SendStatus"];
            /** @description Gmail's ID of the sent message; null when status is unknown. */
            message_id: string | null;
            thread: components["schemas"]["ThreadSummary"] | null;
        };
        LabelNameRequest: {
            name: string;
        };
        /** @enum {string} */
        ActionKind: "builtin" | "skill";
        /**
         * @description What the server and UI do for a locked or built-in action. Null for actions the owner made
         *     and for plain skill actions such as `list-job-postings`.
         * @enum {string}
         */
        ActionHandler: "confirm_classification" | "classify" | "classify_all" | "apply_to_jobs" | "organize_hierarchy" | "archive" | "trash" | "reply" | "forward";
        /** @enum {string} */
        InputMode: "ref" | "last_message" | "full_thread";
        Visibility: components["schemas"]["VisibilityAll"] | components["schemas"]["VisibilityUncategorized"] | components["schemas"]["VisibilityLabelPrefix"] | components["schemas"]["VisibilityAi"] | components["schemas"]["VisibilityTopBar"];
        /** @description Every section, Uncategorized included. */
        VisibilityAll: {
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "all";
        };
        VisibilityUncategorized: {
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "uncategorized";
        };
        /** @description Base and AI sections whose base label starts with `prefix`, ignoring case. Never Uncategorized. */
        VisibilityLabelPrefix: {
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "label_prefix";
            prefix: string;
        };
        /** @description AI sections only. */
        VisibilityAi: {
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "ai";
        };
        /** @description Not a row action. Shown at the top of the app. */
        VisibilityTopBar: {
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            type: "top_bar";
        };
        Action: {
            /** Format: uuid */
            id: string;
            /** @description The seed key; null for actions the owner made. */
            key: string | null;
            label: string;
            /** @description A lucide icon name in kebab case. */
            icon: string;
            kind: components["schemas"]["ActionKind"];
            handler: components["schemas"]["ActionHandler"] | null;
            skill: string | null;
            extra_prompt: string;
            input_mode: components["schemas"]["InputMode"];
            visibility: components["schemas"]["Visibility"];
            locked: boolean;
            draft: boolean;
            /** @description Its place is fixed by code and it is not in the owner's order. */
            forced: boolean;
            /** @description Place in the owner's order; for forced actions, their fixed order. */
            position: number;
            /** @description The saved setting: several ticked emails may share one AI call. False: one call each. */
            together: boolean;
            /** @description The most emails one call of this action can ever take (a library skill's listing says); 1 means the setting can't change anything. */
            per_call_limit: number;
        };
        /** @description Owner-made actions are always skill actions. Visibility may be `all`, `uncategorized` or `label_prefix` only. */
        ActionInput: {
            label: string;
            icon: string;
            /** @description Required unless `draft` is true. */
            skill: string | null;
            extra_prompt: string;
            input_mode: components["schemas"]["InputMode"];
            visibility: components["schemas"]["Visibility"];
            draft: boolean;
            /** @description Several emails in one AI call (true, the default) or one call each. */
            together?: boolean;
        };
        ActionPatch: {
            label?: string;
            icon?: string;
            skill?: string | null;
            extra_prompt?: string;
            input_mode?: components["schemas"]["InputMode"];
            visibility?: components["schemas"]["Visibility"];
            draft?: boolean;
            together?: boolean;
        };
        ActionOrderRequest: {
            ids: string[];
        };
        /** @enum {string} */
        JobMode: "full" | "step";
        JobArgs: {
            mode: components["schemas"]["JobMode"];
            /** @description A pipeline step `key`, or `fit_analysis`. Required when mode is step. */
            step?: string;
            /** @description Names or numbers as the owner typed them. More than 10 is refused by validate_job_request. */
            jobs?: string[];
            threshold?: number;
        };
        RunActionRequest: {
            thread_ids: string[];
            /** @description The section of the row clicked (the first checked row in a bulk selection). With several threads it is not required to hold all of them; see the operation description. */
            section_key: string;
            /** @description Only for apply-to-jobs; one thread only. */
            args?: components["schemas"]["JobArgs"] | null;
            /**
             * @description The page can answer `RunsStarted.local_job`. Classify on a model on the person's computer needs it.
             * @default false
             */
            asks_local: boolean;
            /** @description Library skills, when repeating a request for the emails that are left: the first answer's `ai`. If who answers has changed meanwhile, 422 `action_not_allowed_here` and nothing is sent. */
            ai?: string | null;
        };
        /** @enum {string} */
        RunKind: "skill" | "list_skills" | "propose_skill_update";
        /** @enum {string} */
        RunStatus: "queued" | "firing" | "running" | "needs_input" | "applying" | "completed" | "failed" | "unknown" | "cancelled";
        RunError: {
            /** @description For example `skill_not_found`, `runner_unavailable`, `timeout`, `result_invalid`, `gmail_unavailable`. */
            code: string;
            message: string;
        };
        /** @description Counts only. Never message text. */
        RunOutcome: {
            applied: number;
            failed: number;
            skipped: number;
        };
        RunSummary: {
            id: string;
            /** Format: uuid */
            action_id: string | null;
            kind: components["schemas"]["RunKind"];
            status: components["schemas"]["RunStatus"];
            thread_ids: string[];
            session_url: string | null;
        };
        Run: components["schemas"]["RunSummary"] & {
            /** @description Subject of each email in `thread_ids`, same order, as it was when the run started; null when it was not known. */
            thread_subjects?: (string | null)[];
            skill: string | null;
            /** @description Set when status is needs_input. */
            question: string | null;
            /** @description Set by list-postings results and by needs_input. */
            postings: components["schemas"]["Posting"][] | null;
            outcome: components["schemas"]["RunOutcome"] | null;
            error: components["schemas"]["RunError"] | null;
            /** @description A library skill's checked answer. */
            answer?: components["schemas"]["SkillAnswer"] | null;
            /** @description A model answered this run. The answer was shown to whoever asked and was not stored. */
            answer_not_kept?: boolean;
            /** Format: date-time */
            created_at: string;
            /** Format: date-time */
            updated_at: string;
            /** Format: date-time */
            finished_at: string | null;
        };
        ClassifyAllRequest: {
            /** @description Threads an earlier request of the same click dealt with or did not start (`runs[].thread_ids`, `archived`, `held_thread_ids`). */
            skip_thread_ids?: string[];
            /** @description `RunsStarted.ai` of the first request. */
            ai?: string | null;
            /**
             * @description The page can answer `RunsStarted.local_job`. Classify on a model on the person's computer needs it.
             * @default false
             */
            asks_local: boolean;
        };
        RunsStarted: {
            runs: components["schemas"]["Run"][];
            /**
             * @description Classify only: threads the app archived itself under the `done` rule (`ok`), threads it left alone
             *     because a newer reply arrived (`not_applicable`) and threads Gmail could not read (`failed`).
             */
            archived: components["schemas"]["ThreadResult"][];
            inbox_patch: components["schemas"]["InboxPatch"];
            /** @description Library skills and Classify: who answered. Send it back with a repeat. */
            ai?: string | null;
            /**
             * @description Classify only (0 for every other action). One request reads at most 150 threads' last messages and
             *     stops after about 25 seconds, so it fits Cloud Run's 60-second limit. `remaining` counts the
             *     threads it did not reach. The client repeats the request, with a new idempotency key (and, for a
             *     row or bulk Classify, the threads not yet in `runs[].thread_ids` or `archived`), until it is 0,
             *     and stops on any error or when a request makes no progress. A thread already in an active
             *     classify run is skipped, so repeating never classifies anything twice. On a chosen AI (`ai` is not
             *     `default`) one request reads at most 5 threads and makes one call to the model.
             */
            remaining: number;
            /** @description Not started: they seem to give orders to an AI, and 5 runs of such email (grouped by sender) are already active (on a chosen AI: were made in the last ten minutes). Left as they were. */
            held_thread_ids?: string[];
            /** @description Classify on a chosen AI only. Asked about and given no label; still Uncategorized. */
            unsorted_thread_ids?: string[];
            /** @description Classify on a chosen AI only. They shared a call that was refused or gave no readable answer. They are in `runs[].thread_ids` of that failed run and still to do: a repeat asks about them one at a time. A failed run with `ai_refused` or `result_invalid` does not end a click; three in a row should. */
            retry_thread_ids?: string[];
            /** @description By run id, what a model answered in this request. Never stored and never repeated. */
            answers?: {
                [key: string]: components["schemas"]["SkillAnswer"];
            } | null;
            /**
             * @description The person's AI is a model on their own computer: what the page asks it. The run waits
             *     (`applying`) for `POST /api/local-ai/jobs/{id}/answer`. Never stored and never repeated.
             */
            local_job?: components["schemas"]["LocalJob"] | null;
        };
        LocalRequest: {
            system: string;
            user: string;
            answer_schema: {
                [key: string]: unknown;
            };
            max_tokens: number;
        };
        LocalEmail: {
            thread_id: string;
            subject: string;
        };
        LocalJob: {
            /** Format: uuid */
            id: string;
            request: components["schemas"]["LocalRequest"];
            emails: components["schemas"]["LocalEmail"][];
            /**
             * @description Classify: email that gives orders, one sender's.
             * @default false
             */
            apart: boolean;
        };
        LocalAnswerRequest: {
            text: string;
        };
        LocalCancelRequest: {
            /** @enum {string} */
            reason: "cancelled" | "failed" | "unusable";
        };
        LocalResult: {
            started?: components["schemas"]["RunsStarted"] | null;
            fresh_start?: components["schemas"]["FreshStartRun"] | null;
        };
        LocalStep: {
            run: components["schemas"]["FreshStartRun"];
            job?: components["schemas"]["LocalJob"] | null;
        };
        /** @enum {string} */
        SkillSource: "seed" | "runner" | "typed";
        SkillInfo: {
            name: string;
            description: string;
            source: components["schemas"]["SkillSource"];
        };
        SkillList: {
            skills: components["schemas"]["SkillInfo"][];
            /** Format: date-time */
            refreshed_at: string | null;
        };
        PipelineStep: {
            position: number;
            key: string;
            label: string;
            skill: string | null;
        };
        Settings: {
            /** @description Base label names, in order. */
            label_order: string[];
            non_group_prefixes: string[];
            non_group_names: string[];
            ai_prefix: string;
            /** @description Buttons on each inbox row (Move to group, Label, Archive and the actions). The browser works out which actions fit; the rest are in the row menu. Default 5. */
            row_buttons: number;
            /** @description How many AI skill runs Winnowbox may start per hour; runs over the limit stay queued until the hour has room. Default 600 (or RUNNER_MAX_FIRES_PER_HOUR when the owner has not saved a value). */
            runner_max_fires_per_hour: number;
            /** @description How many AI skill runs may be in flight (firing, running or applying) at once; the rest stay queued. A run waiting for an answer does not count. Default 5 (or RUNNER_MAX_CONCURRENT_RUNS when the owner has not saved a value). */
            runner_max_concurrent_runs: number;
            /** @description Keep the subjects, senders, dates and labels of the inbox in the server's database. Off by default: then they are only in its memory. */
            keep_mail_on_server: boolean;
            /** @description Show the help assistant's robot, where the copy has one. On until this person switches it off. */
            help_assistant: boolean;
        };
        SettingsPatch: {
            label_order?: string[];
            non_group_prefixes?: string[];
            non_group_names?: string[];
            /** @description Whole number from 1 to 10. */
            row_buttons?: number;
            /** @description Whole number from 1 to 10000. */
            runner_max_fires_per_hour?: number;
            /** @description Whole number from 1 to 100. */
            runner_max_concurrent_runs?: number;
            keep_mail_on_server?: boolean;
            help_assistant?: boolean;
        };
        Category: {
            /** @description A base label name, no AI prefix. */
            label: string;
            description: string;
            keywords: string[];
            examples: string[];
        };
        ClassificationInput: {
            general: string;
            categories: components["schemas"]["Category"][];
            archive_done: boolean;
            allow_new_labels: boolean;
        };
        Classification: components["schemas"]["ClassificationInput"] & {
            version: number;
            skill_synced_version: number;
            /** @description The rules text sent with each run. */
            preview: string;
        };
        ClassifyItem: {
            thread_id: string;
            /** @description A base label name, no AI prefix. */
            label: string;
            reason: string;
        };
        ClassifyResult: {
            items: components["schemas"]["ClassifyItem"][];
        };
        OrganizeResult: {
            /** @description Used once to send the reply, then dropped. Never stored. */
            output_text: string;
        };
        PostingsResult: {
            postings: components["schemas"]["AgentPosting"][];
        };
        SkillsResultItem: {
            name: string;
            description: string;
        };
        SkillsResult: {
            skills: components["schemas"]["SkillsResultItem"][];
        };
        /** @description A library skill's answer. Its fields are checked against the skill's answer type; any other field refuses it. */
        SkillAnswerResult: {
            answer: {
                [key: string]: unknown;
            };
        };
        /** @enum {string} */
        SkillAnswerType: "text" | "list" | "calendar" | "table" | "reply_draft";
        /** @enum {string} */
        SkillReads: "email" | "conversation" | "selected_emails" | "selected_conversations";
        AnswerItem: {
            thread_id: string;
            text: string;
            due?: string | null;
            unsure?: boolean;
        };
        AnswerEntry: {
            thread_id: string;
            title: string;
            date: string;
            time?: string | null;
            location?: string | null;
            quote: string;
        };
        AnswerRow: {
            thread_id: string;
            cells: string[];
        };
        /** @description A checked answer. Which optional fields are there follows `type`. */
        SkillAnswer: {
            type: components["schemas"]["SkillAnswerType"];
            /** @description How many emails were handed over. */
            read: number;
            /** @description Emails that seem to give orders to an AI. */
            flagged_thread_ids: string[];
            /** @description A stand-in written in advance: no AI read the emails. */
            example?: boolean;
            /** @description Emails the stand-in has nothing for. */
            no_example_thread_ids?: string[];
            /** @description Emails that could not be checked for instructions. */
            unchecked_thread_ids?: string[];
            /** @description Emails too long to be handed over whole. */
            cut_thread_ids?: string[];
            /** @description Emails kept out of the request because one gives orders to an AI. */
            left_out_thread_ids?: string[];
            /** @description Calendar entries past the first 50, which are not shown. */
            more_entries?: number;
            /** @description Emails of a shared call that the model skipped or listed twice: no answer for them. */
            unanswered_thread_ids?: string[];
            text?: string | null;
            items?: components["schemas"]["AnswerItem"][] | null;
            entries?: components["schemas"]["AnswerEntry"][] | null;
            columns?: string[] | null;
            rows?: components["schemas"]["AnswerRow"][] | null;
            thread_id?: string | null;
            body?: string | null;
        };
        LibrarySkill: {
            slug: string;
            button: string;
            description: string;
            instructions: string;
            reads: components["schemas"]["SkillReads"];
            changes: string[];
            answer: components["schemas"]["SkillAnswerType"];
            reads_words: string;
            changes_words: string;
            answer_words: string;
            /** Format: uuid */
            action_id: string | null;
        };
        SkillLibrary: {
            skills: components["schemas"]["LibrarySkill"][];
            can_run: boolean;
            /** @description The service a run sends the emails to, when skills are answered by a real AI model (the page says so before a first run). Null: none, or demo mode's built-in stand-in, which sends nothing anywhere. */
            ai_service: string | null;
            /** @description Who would answer now. Sent with a run, so it goes there or nowhere. */
            ai: string;
            /** @description The service hands the text on to the company that runs the model. */
            ai_passes_on: boolean;
        };
        SampleEmail: {
            thread_id: string;
            sender: string;
            subject: string;
        };
        SkillTrial: {
            emails: components["schemas"]["SampleEmail"][];
            answer: components["schemas"]["SkillAnswer"];
        };
        /** @description Result of `propose_skill_update`, once the session has emailed the proposed skill text. */
        ProposalResult: {
            emailed: boolean;
        };
        /** @enum {string} */
        AgentStatus: "completed" | "failed" | "needs_input" | "skill_not_found";
        AgentResultRequest: {
            nonce: string;
            status: components["schemas"]["AgentStatus"];
            /** @description By run kind. classify (`ClassifyResult`), organize (`OrganizeResult`), list postings (`PostingsResult`), list skills (`SkillsResult`), propose skill update (`ProposalResult`), library skill (`SkillAnswerResult`). A `failed` or `skill_not_found` report carries none. */
            result?: (components["schemas"]["ClassifyResult"] | components["schemas"]["OrganizeResult"] | components["schemas"]["PostingsResult"] | components["schemas"]["SkillsResult"] | components["schemas"]["ProposalResult"] | components["schemas"]["SkillAnswerResult"]) | null;
            question?: string | null;
            postings?: components["schemas"]["AgentPosting"][] | null;
            /** @description A short reason for `failed`. Never email text. */
            message?: string | null;
        };
        JobThread: {
            id: string;
            subject: string;
            last_message_from_owner: boolean;
            /** @description Email content, as the action's input mode says. Omitted when too long; the session then reads the thread through the Gmail connector. */
            text?: string;
        };
        JobRules: {
            version: number;
            text: string;
        };
        JobLimits: {
            max_jobs: number;
        };
        /** @description The JSON sent as the fire text, at most 48,000 characters. */
        JobSpec: {
            /** @enum {integer} */
            winnowbox_job: 1;
            run_id: string;
            nonce: string;
            kind: components["schemas"]["RunKind"];
            skill: string | null;
            extra_prompt: string;
            /** @description A `JobArgs` for apply-to-jobs, `{}` otherwise. */
            args: {
                [key: string]: unknown;
            };
            threads: components["schemas"]["JobThread"][];
            rules: components["schemas"]["JobRules"] | null;
            delivery: components["schemas"]["Delivery"];
            callback_url: string;
            limits: components["schemas"]["JobLimits"];
            /** @description A library skill's instructions. Left out for every other job. */
            skill_text?: string;
        };
        /** @enum {string} */
        FreshStartScope: "inbox" | "all_mail";
        /**
         * @description `headers` reads sender and subject. `bodies` also reads the newest message of the emails still unclear after that.
         * @enum {string}
         */
        FreshStartDepth: "headers" | "bodies";
        /**
         * @description `ready` means there is nothing left to read.
         * @enum {string}
         */
        FreshStartStatus: "collecting" | "pass1" | "pass2" | "paused" | "ready" | "cancelled" | "failed";
        /** @enum {string} */
        PauseReason: "demo_limit" | "daily_limit" | "out_of_credit" | "busy" | "provider_down" | "not_configured" | "ai_changed";
        /** @enum {string} */
        ProposalStatus: "proposed" | "unclear" | "applied" | "rejected" | "failed";
        /** @enum {string} */
        Confidence: "high" | "medium" | "low";
        PresetLabel: {
            key: string;
            name: string;
            description: string;
            default_on: boolean;
            /** @description The person's own label that stands for this preset. It is used instead. */
            existing_label: string | null;
        };
        FreshStartProvider: {
            /** @description Who answers, as kept on a run (for example own:OpenAI). */
            id: string;
            name: string;
            model: string;
            /** @description It hands the text on to the company that runs the model. */
            passes_on: boolean;
        };
        FreshStartDemo: {
            limit: number;
            used: number;
            remaining: number;
        };
        FreshStartOverview: {
            /** @enum {string} */
            mailbox: "gmail" | "sample" | "not_connected";
            unlabelled_count: number | null;
            ai_available: boolean;
            /** @description The person's own AI account reads: no limits of Winnowbox's apply. */
            own_ai: boolean;
            /** @description The person's model is on their own computer. The page reads the run. */
            local_ai?: boolean;
            provider: components["schemas"]["FreshStartProvider"];
            /** @description Winnowbox's hosted AI reads: its money limit applies. */
            hosted_ai: boolean;
            /** @description Whether `demo` applies. */
            limited: boolean;
            demo: components["schemas"]["FreshStartDemo"];
            max_per_run: number;
            presets: components["schemas"]["PresetLabel"][];
            existing_labels: string[];
            latest_run: components["schemas"]["FreshStartRun"] | null;
            /** @description The last run was deleted because of its age. */
            expired_run?: boolean;
        };
        FreshStartAiConfirm: {
            ai: string;
        };
        FreshStartRunRequest: {
            /** @description The provider id the page showed. If it changed, nothing is started. */
            ai?: string | null;
            limit: number;
            scope: components["schemas"]["FreshStartScope"];
            depth: components["schemas"]["FreshStartDepth"];
            presets: string[];
            /**
             * @description Suggest the run's newsletter label for email with a List-Unsubscribe header, without asking the AI.
             *     Such emails count against no limit.
             */
            newsletters_by_header?: boolean;
        };
        FreshStartRun: {
            /** Format: uuid */
            id: string;
            status: components["schemas"]["FreshStartStatus"];
            scope: components["schemas"]["FreshStartScope"];
            depth: components["schemas"]["FreshStartDepth"];
            /** @description How many emails the person asked for. */
            requested: number;
            /** @description How many were found. It can go down a little when an email turns out to have a label. */
            total: number;
            /** @description Emails with a final answer: suggested or unclear, nothing left to read. */
            processed: number;
            pass1_done: number;
            pass2_total: number;
            pass2_done: number;
            /** @description Suggestions waiting for a decision. */
            proposed: number;
            unclear: number;
            approved: number;
            rejected: number;
            pause_reason: components["schemas"]["PauseReason"] | null;
            /** @description Who the run sends to. */
            ai: string | null;
            /** Format: date-time */
            created_at: string;
            /** Format: date-time */
            finished_at: string | null;
        };
        Proposal: {
            /** Format: uuid */
            id: string;
            thread_id: string;
            sender: string;
            subject: string;
            /** Format: date-time */
            date: string;
            label: string | null;
            /** @description True when approving creates the label. */
            is_new_label: boolean;
            confidence: components["schemas"]["Confidence"] | null;
            read: components["schemas"]["FreshStartDepth"];
            status: components["schemas"]["ProposalStatus"];
            /** @description The email seems to give instructions to the sorter. */
            suspicious: boolean;
            /** @description The sender's bare address: what a sender decision goes by. */
            sender_key: string;
            /** @description Suggested because of its unsubscribe header, without the AI. */
            by_header: boolean;
            /** @description Changed because of what the person turned down for this sender. */
            learned: boolean;
        };
        ProposalBands: {
            high: number;
            medium: number;
            low: number;
            /** @description How many of `high` seem to give instructions to the sorter. */
            high_flagged: number;
        };
        ProposalGroup: {
            label: string;
            is_new_label: boolean;
            count: number;
            high_confidence: number;
            /** @description How many of `count` seem to give instructions to the sorter. */
            flagged: number;
        };
        ProposalText: {
            text: string;
        };
        ProposalPage: {
            items: components["schemas"]["Proposal"][];
            next_cursor: string | null;
            groups: components["schemas"]["ProposalGroup"][];
            bands: components["schemas"]["ProposalBands"];
        };
        DecideItem: {
            /** Format: uuid */
            proposal_id: string;
            label?: string;
            /** @description The person looked at this one email. Needed, in a request of its own, for a `suspicious` one. */
            checked?: boolean;
        };
        DecideRequest: {
            /** @enum {string} */
            decision: "approve" | "reject";
            items: components["schemas"]["DecideItem"][];
            /** @description Also take the approved emails out of the inbox. Off unless asked. */
            archive?: boolean;
            /** Format: uuid */
            approval_id?: string | null;
        };
        SenderDecideRequest: {
            /** Format: uuid */
            proposal_id: string;
            label: string;
            archive?: boolean;
            /** Format: uuid */
            approval_id?: string | null;
        };
        DecideItemResult: {
            /** Format: uuid */
            proposal_id: string;
            status: components["schemas"]["ProposalStatus"];
            error?: string;
            /** @description Done, but not all that was asked: left in the inbox, for example. */
            note?: string;
        };
        DecideResult: {
            results: components["schemas"]["DecideItemResult"][];
            created_labels: string[];
            /** @description Other waiting suggestions that changed because of these decisions. */
            reproposed: number;
            /** @description Sender decisions: how many of that sender's emails are still to do. */
            remaining: number;
            /** @description Sender decisions: flagged emails that were not touched. */
            left_out: number;
        };
        Approval: {
            /** Format: uuid */
            id: string;
            /** Format: date-time */
            created_at: string;
            emails: number;
            archived: number;
            labels: string[];
        };
        ApprovalList: {
            items: components["schemas"]["Approval"][];
        };
        UndoResult: {
            results: components["schemas"]["DecideItemResult"][];
            remaining: number;
        };
        /**
         * @description Who answers a person's skills and Fresh Start. local can't be chosen yet; hosted is switched on at /api/ai/hosted.
         * @enum {string}
         */
        AiMode: "none" | "own" | "local" | "hosted";
        /** @enum {string} */
        AiProblem: "bad_key" | "out_of_credit" | "busy" | "down" | "model_refused" | "bad_answer";
        /**
         * @description Whose mail the person has here, and whether an AI may read it.
         * @enum {string}
         */
        AiMail: "owner" | "sample" | "connected_off" | "connected_clicks" | "connected_all";
        AiProvider: {
            key: string;
            /** @description The company that gets the emails. */
            name: string;
            models: string[];
            data_note: string;
            key_url: string;
            key_help: string;
            passes_on: boolean;
            confirm: string | null;
            sign_in: boolean;
        };
        AiConnection: {
            provider: string;
            last4: string;
            model: string;
            /** @enum {string} */
            state: "ok" | "refused";
            /** Format: date-time */
            created_at: string;
        };
        AiSettings: {
            can_connect: boolean;
            mode: components["schemas"]["AiMode"];
            provider: string | null;
            mail: components["schemas"]["AiMail"];
            /** @description The owner only: Classify runs on the chosen AI. */
            classify_with_chosen?: boolean;
            providers: components["schemas"]["AiProvider"][];
            connections: components["schemas"]["AiConnection"][];
        };
        /** @description Money is in millionths of a US dollar. Days are UTC. */
        AiHosted: {
            available: boolean;
            unavailable_reason: string | null;
            /** @description Chosen. With needs_agreement nothing is sent until agreed again. */
            on: boolean;
            needs_agreement: boolean;
            version: string;
            statement: string;
            /** Format: date-time */
            agreed_at: string | null;
            model: string;
            model_company: string;
            /** @enum {string} */
            reader: "nobody" | "built_in" | "deployment" | "own" | "local" | "hosted";
            recipients: string[];
            mail: components["schemas"]["AiMail"];
            unlimited: boolean;
            daily_limit_micro_usd: number;
            used_micro_usd: number;
            everyone_used_up: boolean;
            typical_action_micro_usd: number;
            typical_action_emails: number;
            typical_action_email_chars: number;
            actions_per_day: number;
            actions_left: number;
            /** Format: date-time */
            resets_at: string;
        };
        AiHostedRequest: {
            on: boolean;
            version?: string | null;
        };
        AiKeyRequest: {
            key: string;
            model?: string | null;
            /** @default false */
            confirmed: boolean;
        };
        AiModelRequest: {
            model: string;
        };
        AiChoiceRequest: {
            mode: components["schemas"]["AiMode"];
            provider?: string | null;
        };
        AiClassifyRequest: {
            chosen: boolean;
        };
        AiTestResult: {
            ok: boolean;
            problem: components["schemas"]["AiProblem"] | null;
        };
        AiSignInStart: {
            url: string;
        };
        AiSignInFinish: {
            state: string;
            code: string;
        };
        /** @enum {string} */
        GmailOp: "profile" | "list_labels" | "create_label" | "rename_label" | "delete_label" | "list_inbox_thread_ids" | "list_unlabelled_thread_ids" | "get_thread" | "get_message" | "inline_image" | "modify_thread" | "trash_thread" | "send" | "history_since";
        /**
         * @description Which Gmail error the fake raises (auth, rate_limited, not_found, unavailable, label_exists, history_expired).
         * @enum {string}
         */
        GmailFailure: "auth" | "rate_limited" | "not_found" | "unavailable" | "label_exists" | "history_expired";
        FailNextRequest: {
            op: components["schemas"]["GmailOp"];
            error: components["schemas"]["GmailFailure"];
        };
        AddMessageRequest: {
            thread_id: string;
            from_owner: boolean;
            text: string;
            /** @description Used only when the thread is created. */
            subject?: string;
            /** @description Used only when the thread is created. Unknown names are created as user labels. */
            label_names?: string[];
        };
        AddMessageResult: {
            thread_id: string;
            message_id: string;
        };
        RunnerCompleteRequest: {
            run_id: string;
            /** @default completed */
            status: components["schemas"]["AgentStatus"];
            result?: (components["schemas"]["ClassifyResult"] | components["schemas"]["OrganizeResult"] | components["schemas"]["PostingsResult"] | components["schemas"]["SkillsResult"] | components["schemas"]["ProposalResult"]) | null;
            question?: string | null;
            postings?: components["schemas"]["AgentPosting"][] | null;
        };
        ClockRequest: {
            /** Format: date-time */
            now: string | null;
        };
        /** @enum {string} */
        PlanId: "free" | "plus" | "pro";
        /**
         * @description `off` shows the plans and takes no payment.
         * @enum {string}
         */
        PaymentsMode: "off" | "standin" | "test" | "live";
        /** @enum {string} */
        PlanState: "free" | "paid" | "pending" | "problem";
        Plan: {
            id: components["schemas"]["PlanId"];
            name: string;
            usd_per_month: number;
            for_whom: string;
            includes: string[];
        };
        CurrentPlan: {
            plan: components["schemas"]["PlanId"];
            state: components["schemas"]["PlanState"];
            /** Format: date-time */
            renews_at: string | null;
            /** Format: date-time */
            ends_at: string | null;
        };
        BillingInfo: {
            payments: components["schemas"]["PaymentsMode"];
            prices_are_examples: boolean;
            plans: components["schemas"]["Plan"][];
            current: components["schemas"]["CurrentPlan"];
        };
        CheckoutRequest: {
            plan: components["schemas"]["PlanId"];
        };
        PageAddress: {
            url: string;
        };
    };
    responses: {
        /** @description No session, or a bad agent token or nonce. Code `unauthorized`. */
        Unauthorized: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description Wrong password. Code `invalid_credentials`. */
        InvalidCredentials: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description CSRF token or Origin check failed (`csrf_failed`, `origin_not_allowed`), or the thing is locked (`action_locked`). */
        Forbidden: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description Unknown thread, label, action or run (`not_found`). */
        NotFound: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description A repeat in flight (`idempotency_in_flight`), a name that exists (`label_exists`), a duplicate send (`duplicate_send`), a run that is not active (`run_not_active`), an unfinished Fresh Start run (`run_active`), or a mailbox the person connected themselves and whose access has ended, so that they have to reconnect it (`gmail_unavailable`). */
        Conflict: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description Invalid input (`validation_error` and the specific codes), a missing `Idempotency-Key` (`idempotency_key_missing`), or the same key with a different body (`idempotency_key_reused`). */
        Unprocessable: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description Rate limited (`rate_limited`, `fire_limit`). */
        TooManyRequests: {
            headers: {
                /** @description Seconds to wait. */
                "Retry-After"?: number;
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description Gmail or the runner is unreachable (`gmail_unavailable`, `runner_unavailable`). */
        BadGateway: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ErrorResponse"];
            };
        };
        /** @description One result per requested thread, in request order, and the patch for the client's inbox. A partial failure is still 200. */
        ThreadChanges: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["ThreadChanges"];
            };
        };
        /** @description Gmail accepted the message (`sent`), or its answer was lost and the sent message was not found (`unknown`). */
        SendResult: {
            headers: {
                [name: string]: unknown;
            };
            content: {
                "application/json": components["schemas"]["SendResult"];
            };
        };
    };
    parameters: {
        AiProviderPath: string;
        /** @description The `csrf_token` from `GET /api/session`. */
        CsrfToken: string;
        /** @description A UUID the browser makes once per click. */
        IdempotencyKey: string;
        ThreadId: string;
        LabelId: string;
        ActionId: string;
        RunId: string;
        FreshStartRunId: string;
    };
    requestBodies: never;
    headers: never;
    pathItems: never;
};
export type $defs = Record<string, never>;
export interface operations {
    getHealth: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The process is up. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Health"];
                };
            };
        };
    };
    login: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LoginRequest"];
            };
        };
        responses: {
            /** @description Signed in. Sets the `__Host-winnowbox_session` cookie (HttpOnly, Secure, SameSite=Strict, 14 days). */
            204: {
                headers: {
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["InvalidCredentials"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    logout: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Signed out. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    getPublicConfig: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The public settings. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PublicConfig"];
                };
            };
        };
    };
    startGoogleSignIn: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description To Google's sign-in page. */
            303: {
                headers: {
                    Location?: string;
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content?: never;
            };
            404: components["responses"]["NotFound"];
        };
    };
    finishGoogleSignIn: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description A plain page. This address has an account that isn't linked to Google. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "text/html": string;
                };
            };
            /** @description Signed in (sets the session cookie, as sign-in does) and on to `/`, or failed and on to `/login?error=google`. */
            303: {
                headers: {
                    Location?: string;
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content?: never;
            };
            404: components["responses"]["NotFound"];
        };
    };
    signup: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SignupRequest"];
            };
        };
        responses: {
            /** @description Signed up and signed in. Sets the session cookie, as sign-in does. */
            204: {
                headers: {
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content?: never;
            };
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    listAccounts: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The owner first, then the newest (at most 1000), and how many there are. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OwnerAccounts"];
                };
            };
            404: components["responses"]["NotFound"];
        };
    };
    switchAccount: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["OwnerAccountPatch"];
            };
        };
        responses: {
            /** @description The account's id and whether it is on now. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OwnerAccountState"];
                };
            };
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    updateAccount: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AccountPatch"];
            };
        };
        responses: {
            /** @description The account. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AccountUser"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    getGmailConnection: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The connection. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GmailConnection"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    deleteGmailConnection: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Disconnected. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GmailDisconnected"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    answerDifferentGmailMailbox: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GmailDifferentMailbox"];
            };
        };
        responses: {
            /** @description The connection. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GmailConnection"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    startGmailConnection: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Google's consent page for this one trip. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GmailConnectionStart"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    finishGmailConnection: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["GmailConnectionFinish"];
            };
        };
        responses: {
            /** @description Connected. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GmailConnection"];
                };
            };
            /** @description Not connected. */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            /** @description Google could not be reached. */
            502: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
        };
    };
    exportAccount: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The file (`Content-Disposition` attachment). */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AccountExport"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    deleteAccount: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AccountDelete"];
            };
        };
        responses: {
            /** @description Deleted. The cookies are cleared. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    changePassword: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PasswordChange"];
            };
        };
        responses: {
            /** @description Changed. Sets a new session cookie. */
            204: {
                headers: {
                    "Set-Cookie"?: string;
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    getSession: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Signed in. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SessionInfo"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    getStatus: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Current status. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Status"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    getInbox: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The inbox. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Inbox"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    syncInbox: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["SyncRequest"];
            };
        };
        responses: {
            /** @description Sync complete. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Inbox"];
                };
            };
            /** @description Sync in progress. Ask again. */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SyncProgress"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    getThread: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["ThreadId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The thread with its messages, oldest first. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ThreadDetail"];
                };
            };
            401: components["responses"]["Unauthorized"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            502: components["responses"]["BadGateway"];
        };
    };
    getFormattedMessage: {
        parameters: {
            query?: {
                images?: boolean;
            };
            header?: never;
            path: {
                id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The sanitized HTML. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FormattedBody"];
                };
            };
            401: components["responses"]["Unauthorized"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    setImageSender: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ImageSender"];
            };
        };
        responses: {
            /** @description Saved. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImageSender"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    getMailImage: {
        parameters: {
            query: {
                t: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The picture. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "image/*": string;
                };
            };
            401: components["responses"]["Unauthorized"];
            404: components["responses"]["NotFound"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    changeThreadLabels: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChangeLabelsRequest"];
            };
        };
        responses: {
            200: components["responses"]["ThreadChanges"];
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    moveThreads: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["MoveRequest"];
            };
        };
        responses: {
            200: components["responses"]["ThreadChanges"];
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    confirmClassification: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ConfirmRequest"];
            };
        };
        responses: {
            200: components["responses"]["ThreadChanges"];
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    archiveThreads: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ThreadIdsRequest"];
            };
        };
        responses: {
            200: components["responses"]["ThreadChanges"];
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    trashThreads: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ThreadIdsRequest"];
            };
        };
        responses: {
            200: components["responses"]["ThreadChanges"];
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    replyToThread: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["ThreadId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReplyRequest"];
            };
        };
        responses: {
            200: components["responses"]["SendResult"];
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    forwardThread: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["ThreadId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ForwardRequest"];
            };
        };
        responses: {
            200: components["responses"]["SendResult"];
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    listLabels: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description All user labels, sorted by name ignoring case. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Label"][];
                };
            };
            401: components["responses"]["Unauthorized"];
            409: components["responses"]["Conflict"];
            502: components["responses"]["BadGateway"];
        };
    };
    createLabel: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LabelNameRequest"];
            };
        };
        responses: {
            /** @description Created. */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Label"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    deleteLabel: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["LabelId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Deleted. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    renameLabel: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["LabelId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LabelNameRequest"];
            };
        };
        responses: {
            /** @description Renamed. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Label"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    listActions: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Actions. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Action"][];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    createAction: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ActionInput"];
            };
        };
        responses: {
            /** @description Created. */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Action"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    reorderActions: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ActionOrderRequest"];
            };
        };
        responses: {
            /** @description The new order. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Action"][];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    deleteAction: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["ActionId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Deleted. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    updateAction: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["ActionId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ActionPatch"];
            };
        };
        responses: {
            /** @description Updated. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Action"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    runAction: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["ActionId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RunActionRequest"];
            };
        };
        responses: {
            /** @description Runs started or returned. */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunsStarted"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    getSkillLibrary: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The gallery. `can_run` is false when the person's AI can't be held to a skill's listing. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SkillLibrary"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    getSkillExample: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The sample emails and the answer. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SkillTrial"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    addLibrarySkill: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The action. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Action"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    classifyAll: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["ClassifyAllRequest"];
            };
        };
        responses: {
            /** @description Runs started. */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RunsStarted"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    listRuns: {
        parameters: {
            query?: {
                /** @description When true, only runs that are queued, firing, running, applying or needs_input. */
                active?: boolean;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Runs. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Run"][];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    getRun: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["RunId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The run. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Run"];
                };
            };
            401: components["responses"]["Unauthorized"];
            404: components["responses"]["NotFound"];
        };
    };
    cancelRun: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["RunId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The run after the call. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Run"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    listSkills: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Cached skills. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SkillList"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    refreshSkills: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Run started. */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Run"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    listPipelineSteps: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Steps. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PipelineStep"][];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    getSettings: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Settings. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Settings"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    updateSettings: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SettingsPatch"];
            };
        };
        responses: {
            /** @description Settings after the change. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Settings"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    getClassification: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Rules. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Classification"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    updateClassification: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ClassificationInput"];
            };
        };
        responses: {
            /** @description Rules after the change. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Classification"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    sendClassificationToClaude: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Run started. */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Run"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    markClassificationSynced: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Rules after the change. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Classification"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    getFreshStart: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The overview. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FreshStartOverview"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    startFreshStart: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FreshStartRunRequest"];
            };
        };
        responses: {
            /** @description The new run. Nothing has been read yet; call `step`. */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FreshStartRun"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    getFreshStartRun: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["FreshStartRunId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The run. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FreshStartRun"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    stepFreshStart: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["FreshStartRunId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The run after the step. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FreshStartRun"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    confirmFreshStartAi: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["FreshStartRunId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FreshStartAiConfirm"];
            };
        };
        responses: {
            /** @description The run after the call. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FreshStartRun"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    cancelFreshStart: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["FreshStartRunId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The run after the call. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["FreshStartRun"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    listFreshStartProposals: {
        parameters: {
            query?: {
                status?: components["schemas"]["ProposalStatus"];
                /** @description Only suggestions of this label. */
                label?: string;
                /** @description The `next_cursor` of the page before. */
                cursor?: string;
            };
            header?: never;
            path: {
                id: components["parameters"]["FreshStartRunId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description One page. `groups` always covers every suggestion still waiting (`proposed`), whatever the filter. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProposalPage"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            422: components["responses"]["Unprocessable"];
        };
    };
    readFreshStartText: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["FreshStartRunId"];
                proposal_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The excerpt. Empty when the message had no text. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProposalText"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            502: components["responses"]["BadGateway"];
        };
    };
    decideFreshStart: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["FreshStartRunId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["DecideRequest"];
            };
        };
        responses: {
            /** @description One result per item, in request order. A partial failure is still 200. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DecideResult"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    decideFreshStartSender: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["FreshStartRunId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SenderDecideRequest"];
            };
        };
        responses: {
            /** @description One result per email that was tried, how many are left, and how many flagged ones were left out. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DecideResult"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    listFreshStartApprovals: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["FreshStartRunId"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description The approvals. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ApprovalList"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            422: components["responses"]["Unprocessable"];
        };
    };
    undoFreshStartApproval: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path: {
                id: components["parameters"]["FreshStartRunId"];
                approval_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description One result per email that was tried, and how many are left. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UndoResult"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    getAiSettings: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettings"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
        };
    };
    addAiKey: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path: {
                provider: components["parameters"]["AiProviderPath"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiKeyRequest"];
            };
        };
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettings"];
                };
            };
            /** @description Refused. */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    removeAiKey: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path: {
                provider: components["parameters"]["AiProviderPath"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettings"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
        };
    };
    changeAiModel: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path: {
                provider: components["parameters"]["AiProviderPath"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiModelRequest"];
            };
        };
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettings"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            422: components["responses"]["Unprocessable"];
        };
    };
    testAiKey: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path: {
                provider: components["parameters"]["AiProviderPath"];
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiTestResult"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    getHostedAi: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description OK */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiHosted"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    switchHostedAi: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiHostedRequest"];
            };
        };
        responses: {
            /** @description OK */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiHosted"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    chooseAi: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiChoiceRequest"];
            };
        };
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettings"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    chooseAiForClassify: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiClassifyRequest"];
            };
        };
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettings"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Unprocessable"];
        };
    };
    answerLocalJob: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path: {
                id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LocalAnswerRequest"];
            };
        };
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LocalResult"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    keepLocalJob: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path: {
                id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description OK. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    cancelLocalJob: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path: {
                id: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LocalCancelRequest"];
            };
        };
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LocalResult"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    nextLocalFreshStart: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path: {
                id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LocalStep"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    startOpenRouter: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSignInStart"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    finishOpenRouter: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiSignInFinish"];
            };
        };
        responses: {
            /** @description OK. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiSettings"];
                };
            };
            /** @description Refused. */
            400: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorResponse"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
        };
    };
    postRunResult: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: components["parameters"]["RunId"];
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AgentResultRequest"];
            };
        };
        responses: {
            /** @description Accepted. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    getNextJob: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description A job. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobSpec"];
                };
            };
            /** @description Nothing queued. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    getBilling: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Plans and the current plan. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BillingInfo"];
                };
            };
            401: components["responses"]["Unauthorized"];
        };
    };
    startCheckout: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CheckoutRequest"];
            };
        };
        responses: {
            /** @description Where to send the browser. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageAddress"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            422: components["responses"]["Unprocessable"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    openPortal: {
        parameters: {
            query?: never;
            header: {
                /** @description The `csrf_token` from `GET /api/session`. */
                "X-CSRF-Token": components["parameters"]["CsrfToken"];
                /** @description A UUID the browser makes once per click. */
                "Idempotency-Key": components["parameters"]["IdempotencyKey"];
            };
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Where to send the browser. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageAddress"];
                };
            };
            401: components["responses"]["Unauthorized"];
            403: components["responses"]["Forbidden"];
            404: components["responses"]["NotFound"];
            502: components["responses"]["BadGateway"];
        };
    };
    billingWebhook: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Handled, or nothing to do. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            403: components["responses"]["Forbidden"];
            429: components["responses"]["TooManyRequests"];
            502: components["responses"]["BadGateway"];
        };
    };
    testReset: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Reset. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    testGmailFailNext: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["FailNextRequest"];
            };
        };
        responses: {
            /** @description Armed. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: components["responses"]["Unprocessable"];
        };
    };
    testGmailAddMessage: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AddMessageRequest"];
            };
        };
        responses: {
            /** @description Added. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AddMessageResult"];
                };
            };
            422: components["responses"]["Unprocessable"];
        };
    };
    testRunnerComplete: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RunnerCompleteRequest"];
            };
        };
        responses: {
            /** @description The run after the result was applied. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Run"];
                };
            };
            404: components["responses"]["NotFound"];
            409: components["responses"]["Conflict"];
            422: components["responses"]["Unprocessable"];
        };
    };
    testHostedAi: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Done. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    testClock: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ClockRequest"];
            };
        };
        responses: {
            /** @description Clock set. */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: components["responses"]["Unprocessable"];
        };
    };
}
