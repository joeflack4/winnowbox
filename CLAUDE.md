# Working on Winnowbox

## Tests: value them, keep them light
Tests protect the owner's real mail, so they matter. But Winnowbox has one user, and speed of iteration matters more right now than coverage. Test heavily for big releases, not for every feature change.

**For a normal feature or fix:**
- Add at most a handful of tests, usually 5 or fewer, and prefer end-to-end Playwright tests of what the owner actually does.
- Update or delete tests that the change made outdated, instead of adding more next to them. Fewer, current tests beat many stale ones.
- Run only the tests near what you changed, plus the default quick run. Don't run the full suite or repeat runs to prove a point.
- Skip tests for wording, styling and layout tweaks unless something broke before.

**Always test, even for small changes,** anything that can harm real mail or leak data: sending, deleting or archiving, label changes, what the Claude agent is allowed to do, sign-in and security checks, database migrations, and anything that could show the wrong person's data or a secret.

**For a big release** (many changes together, a new integration, or before other people use it): run the full suite and fill the gaps. The command is `scripts/test-all.sh` (every pytest, Vitest and Playwright test, on desktop and phone).

## Shipping
- Ship each request on its own, as soon as it works, rather than stacking several into one big update.
- Pushing to `main` deploys the live app after the checks pass. The live app shows real email: never record, screenshot or test against it. Use the local demo mode for that.
- The repo is public: no personal addresses, project IDs, the live app's address or secrets in code, docs, commits or test data.
