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
