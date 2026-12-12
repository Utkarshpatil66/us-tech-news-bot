# NewsPilot

NewsPilot is a mobile-first PWA for the existing news workflow. The public GitHub Pages deployment reads only already-public workflow metadata and delivered records. It has no private credentials, private snapshot files, or publishing controls. An owner deployment on Cloudflare Workers serves the same build with an authenticated API.

## Install

Open the deployed URL in Chrome on Android and choose **Install app** in the browser menu. On iOS open it in Safari, use **Share → Add to Home Screen**, and launch the new icon. The service worker caches the app shell. Offline startup uses a limited last-known public snapshot. Private dashboard responses are neither service-worker cached nor stored in local storage.

## Provision the owner deployment

1. Use a Cloudflare account on **Workers Free**. Create a Workers KV namespace (for example `newspilot`) under **Storage & databases → KV**. Sign Wrangler into that account with `npx wrangler login`.
2. In GitHub, create an expiring fine-grained personal access token for **only** `Utkarshpatil66/us-tech-news-bot`. Set **Actions: Read and write**, **Variables: Read and write**, and **Contents: Read-only**. GitHub grants metadata read access. The token is used only on the Worker.
3. Inside `newspilot/`, copy `wrangler.example.jsonc` to the ignored local `wrangler.jsonc`. Replace `REPLACE_WITH_KV_ID` with the namespace ID. Confirm `REPOSITORY` and `DEFAULT_BRANCH`. Run `npm ci`, `npm run build`, then `npx wrangler deploy`. The app and API use the same origin.
4. Generate three independent, high-entropy keys (for example `openssl rand -hex 32` three times). Store one as your owner login key in a password manager. Run `npx wrangler secret put OWNER_KEY`, `npx wrangler secret put SESSION_KEY`, `npx wrangler secret put INGEST_KEY`, and `npx wrangler secret put GH_TOKEN`. Paste the corresponding values privately at each prompt. Never put them into the frontend, repository variables, URLs, or public config. Rotating `SESSION_KEY` revokes existing sessions.
5. In the GitHub repository's **Settings → Secrets and variables → Actions → Secrets**, set `NEWSPILOT_INGEST_URL` to the exact Worker HTTPS URL with `/api/ingest` appended. Set `NEWSPILOT_INGEST_KEY` to the same value as the Worker's `INGEST_KEY`. From the next workflow execution, aggregate counts and bounded story details are stored in private KV. Raw execution logs are not copied.
6. Open the Worker URL, choose **Settings → Owner access**, and sign in with the owner key. Confirm the scheduler status and data. For a non-publishing end-to-end telemetry check, dispatch **news-bot → dry-run**. Scheduling and publishing remain owned by the existing GitHub Actions workflow.

## Verify and switch to Cloudflare Cron

The example Wrangler configuration includes a 12-minute UTC trigger and a Free-compatible SQLite Durable Object. Deploy it with the same Worker and KV namespace as the owner service above. If upgrading an existing Worker, retain its KV ID and any deployed migration history, then add the `cron-gate-v1` migration once.

1. Create a second expiring fine-grained GitHub token scoped to **only** this repository. Grant **Actions: Read and write** and **Variables: Read-only**. Install it with `npx wrangler secret put CRON_GH_TOKEN` inside `newspilot/`. This credential does not need Contents access or permission to change variables. Keep the separate `GH_TOKEN` for authenticated owner controls.
2. Keep `NEWSPILOT_SCHEDULER` absent or set to `github` in **GitHub → Settings → Secrets and variables → Actions → Variables**. From this state, the deployed Worker records cron heartbeats without running production jobs. Set `NEWSPILOT_CLOUDFLARE_PROBE=true` in the same GitHub variables screen.
3. Wait for the next Cloudflare tick and find a **Cloudflare probe** run in the GitHub news-bot workflow. Its dedicated probe job makes no RSS, Gemini, Buffer, or X calls. On the following tick, **Settings → View scheduler** in NewsPilot must show **Probe: Verified** with the GitHub run link. A manual run is not a substitute for this check. If a probe finishes unsuccessfully, correct the error and leave the probe variable `false` for one tick before setting it `true` again.
4. Once verified, set `NEWSPILOT_CLOUDFLARE_PROBE=false`. Confirm the news-bot workflow has no queued or running jobs. Set **`NEWSPILOT_SCHEDULER=cloudflare`**. This single change lets Cloudflare dispatch production and prevents GitHub-native cron events from entering the production job. Leave the GitHub workflow enabled because Cloudflare calls that same workflow. The first production run should be named **Cloudflare cron**. Keep the existing publishing toggle and quota settings.
5. To roll back, allow any in-flight run to finish, then set **`NEWSPILOT_SCHEDULER=github`**. Leave the probe variable false. Cloudflare returns to observation and native GitHub cron becomes eligible again.

Cloudflare Cron runs are GitHub `workflow_dispatch` events, identified by the Cloudflare run name and slot. They are distinct from owner dispatches and native GitHub `schedule` events. The existing Actions concurrency group serializes all jobs. The Durable Object reserves each slot before dispatch, checks for a queued or running workflow, and does not retry ambiguous submissions for the same slot. GitHub rejects expired Cloudflare slots before invoking the bot. Sanitized heartbeat and dispatch records go to private KV with 30-day retention. The owner dashboard shows the current authority, last tick, dispatch result, and probe status.

The owner controls require a signed, Secure, HttpOnly, SameSite=Strict session and same-origin JSON requests. Cloudflare rate limits sign-ins and controls. Changing settings requires confirmation and a successful GitHub response. Requested and confirmed outcomes are audited. The emergency stop prevents new jobs and does not recall posts already submitted to Buffer. Pausing publishing keeps RSS-only monitoring enabled. The public Pages deployment never serves owner controls.

## Data and limits

- GitHub supplies workflows, their trigger types and outcomes, and the existing publishing records. A successful manual run does not establish scheduled health.
- The private receiver records activity from the time it is configured. Missing historical data stays unavailable. Rejection counts include shortlist entries not selected by the editorial pipeline. Buffer quotas are the last reported GraphQL balances. GitHub and Cloudflare are queried for dashboard reads; Gemini, Buffer and X are not.
- Post delivery uses existing state. A Buffer-scheduled entry is distinct from recorded delivery. Historical generated images with no downloadable source are shown as unavailable. Buffer documents post metrics as experimental and Free-account dashboard metrics as unavailable. NewsPilot does not assume access or show invented engagement.
- Date ranges use UTC. Charts cover observed dates and recent workflow lists are bounded. Publishing preferences preserve the five-post ceiling and a minimum importance threshold of 75. Category filters affect the News view; news discovery categories come from the existing RSS registry.
- Telemetry aggregates retain up to 30 days and the latest 80 run detail records and 160 stories. Owner-control audits expire after 30 days.
- GitHub Pages and Cloudflare Workers/KV Free add no required monthly charge. Keep both services on free plans.

## Development

```sh
npm ci
npm test
npm run build
npm run dev
```

Brand name, repository and X handle are centralized in `branding.json`. The Pages workflow deploys only the static build and does not call the news workflow.
