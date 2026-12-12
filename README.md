# Autonomous US Tech News X Bot

GitHub Actions checks official RSS and Google News RSS every 12 minutes. The bot clusters coverage, prioritizes the last six hours, and asks Gemini to rank confirmed US technology stories and write one 8–18-word headline. It validates a relevant image with documented reuse rights, uploads the bytes to Buffer, and schedules the headline plus image on the connected X channel. Breaking stories schedule first and as soon as two minutes out. Each run schedules at most one post, with a default daily cap of five.

```text
Official RSS + Google News RSS
  → existing feed parser, URL normalization and story clustering
  → Gemini ranking, evidence check and headline validation
  → approved announcement, article or press image
  → Buffer file upload
  → Git state reservation → Buffer automatic X scheduling → delivery reconciliation
```

## GitHub Actions setup

1. Apply the changes to a branch of your public repository and merge them to its default branch. Confirm repository **Settings → Actions → General** allows GitHub Actions and that the workflow's `contents: write` token can commit `data/state.json` to the default branch. Use a branch rule that permits these state commits. Standard hosted runners in public repositories have no per-minute charge. [GitHub billing](https://docs.github.com/en/actions/concepts/billing-and-usage)
2. Connect the intended X profile in Buffer through Buffer's official authorization flow. From **Settings → API**, create a personal API key with account and channel read access, posts read/write access, and `assets:write`. Keep the account on Free and leave paid API credits disabled. [Buffer quick start](https://developers.buffer.com/guides/getting-started.html) · [Buffer media upload scopes](https://developers.buffer.com/guides/hosting-media.html)
3. Use the Buffer GraphQL Explorer or `python -m app.tech --verify-buffer` with a local `BUFFER_API_KEY` to find the X channel ID. With the CLI, set `BUFFER_CHANNEL_ID` and rerun the check to verify the exact target. The default discovery uses the first Buffer organization, so create the key for the organization that owns the X channel. [Buffer GraphQL Explorer](https://developers.buffer.com/explorer.html)
4. In Google AI Studio, create a Gemini key for a project on the Free tier. In GitHub **Settings → Secrets and variables → Actions → Secrets**, add the three values below. [Google AI Studio pricing](https://ai.google.dev/gemini-api/docs/pricing)
5. Record approved image sources as described below. Run **Actions → news-bot → Run workflow → dry-run** on the default branch, then run **verify-buffer**. Use the separate unpublished draft test to verify the image upload and attachment on your actual channel.
6. Under **Settings → Secrets and variables → Actions → Variables**, add `ENABLE_TECH_PUBLISHING=true` to enable automatic scheduled runs. Check the next Actions result and confirm the first eligible post reaches X with its image. Set the variable to `false` to pause future scheduling. Posts already scheduled in Buffer are managed there.

| GitHub repository secret | Value |
| --- | --- |
| `GEMINI_API_KEY` | Gemini API key from the Free project |
| `BUFFER_API_KEY` | Buffer personal API key |
| `BUFFER_CHANNEL_ID` | ID of the connected X channel |

| Optional repository variable | Default | Effect |
| --- | --- | --- |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model available on the project's Free tier |
| `BOT_TIMEZONE` | `UTC` | Time zone for calendar-day quotas |
| `TECH_DAILY_LIMIT` | `5` | Posts per day, 1–10. Higher values can exhaust Buffer's free allotment |
| `TECH_AI_DAILY_LIMIT` | `35` | Editorial batches per day, 1–120 |
| `TECH_IMPORTANCE_THRESHOLD` | `75` | Minimum editorial score, 75–100 |

`AI_PROVIDER` selects the existing local AI adapter. The cloud workflow is configured for Gemini and needs only the three secrets above.

## Image permissions

The [image permissions file](data/tech_image_permissions.json) can be empty. Public RSS thumbnails and Open Graph metadata do not establish permission to republish. The bot checks documented announcement images first, then reusable assets keyed as `asset:Exact subject` with an `image_url`, rights, permission URL, and credit. For supported product launches, it checks Commons for exact-model public-domain or CC0 photos without attribution requirements, caching results and misses. Its fallback is an original Pillow headline card.

Add entries for exact canonical article URLs or, when your license covers future images, a publisher's HTTPS path ending in `/` with an exact `image_host` for its licensed CDN. Each entry requires `rights`, `permission_url`, and `credit`. An exact article entry can specify `image_url` to use an approved press asset for that article. Otherwise the bot checks the story's Open Graph or Twitter image first and then its RSS thumbnail. Official sources take priority within a story. Use section-wide permission only if it covers the qualifying announcement and thumbnail images, redistribution through Buffer and X, and the requested credit treatment. Use assets whose terms allow the headline-only post format.

```json
{
  "https://publisher.example/news/product-launch": {
    "image_url": "https://media.publisher.example/press/product-launch.jpg",
    "rights": "Written permission for this asset on X",
    "permission_url": "https://publisher.example/press/media-terms",
    "credit": "Publisher press office"
  }
}
```

The download is held in memory, capped at 5 MB, decoded as JPEG or PNG, and discarded after the run. Image source and rights are stored in `data/state.json`. On a public repository that file is visible to readers. Keep permission URLs and attribution free of confidential information.

For a specific story, look for an exact-match public-domain or CC0 asset on [Wikimedia Commons](https://commons.wikimedia.org/wiki/Commons:Reusing_content_outside_Wikimedia), relevant [NIST media](https://www.nist.gov/copyrights-disclaimers), or relevant [NASA media](https://www.nasa.gov/nasa-brand-center/images-and-media/). Check the individual asset for third-party ownership, required credit, and any limits on social redistribution before adding it. Only use media whose public attribution terms are compatible with a headline-only post.

## Tests and verification

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
# Populate .env from .env.example for these account checks.
python -m app.tech
python -m app.tech --verify-buffer
python -m app.tech --buffer-draft-image path/to/authorized-test-image.jpg
```

The unit suite mocks Buffer. The default CLI and Actions dry runs exercise the editorial pipeline without creating Buffer posts. The draft command uploads an authorized local image and creates an unpublished draft. Inspect its image preview on the intended X channel before enabling automatic publishing. A successful draft verifies API upload and attachment on your account. A successful scheduled delivery verifies Buffer-to-X autopublishing. [Buffer draft API](https://developers.buffer.com/examples/create-draft-post.html)

## Scheduling and recovery

Cron runs at minutes 03, 15, 27, 39 and 51 on the default branch. GitHub can delay or drop scheduled events. Every run scans up to 12 hours of recent RSS coverage and prioritizes the first six hours. Workflow concurrency prevents overlapping runs and the job has a seven-minute timeout. The existing monthly keepalive workflow supports public repositories with extended quiet periods. [GitHub scheduling](https://docs.github.com/en/actions/how-tos/troubleshoot-workflows#scheduled-workflows-running-at-unexpected-times)

The bot commits a reservation before creating a Buffer post. A timeout or uncertain response leaves the reservation `pending` to prevent duplicates. Check Buffer before resolving it. If Buffer created a post, record its `buffer_id` and set its status to `scheduled` for reconciliation. If Buffer confirms no post was created, change the reservation to `rejected`. Successful deliveries record the actual publication time. Buffer delivery errors are reported in Actions and marked `needs_review`. Git pushes are fast-forward only. If the default branch advances while a run is checkpointing, the run fails safely.

## Free-tier costs and restrictions

Expected cost is **₹0/month** with a public GitHub repository, standard Ubuntu runners, a Gemini Free project and Buffer Free within quota. There are about 3,600 scheduled checks in a 30-day month. Private GitHub Free repositories have 2,000 included minutes and can exhaust that allowance at this cadence. Gemini limits depend on model and project. Buffer Free allows 10 queued posts per channel and includes 1,000 GraphQL requests per connected channel per 30 days, up to 3,000. Shared usage, repeated API failures, or higher posting caps reduce the margin. File uploads have separate limits. [GitHub billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) · [Gemini pricing](https://ai.google.dev/gemini-api/docs/pricing) · [Buffer pricing](https://buffer.com/pricing) · [Buffer API limits](https://developers.buffer.com/guides/api-limits.html)

Enabled scheduled runs skip Gemini when no fresh candidate remains or the batch has already been reviewed. Buffer creation requires a validated editorial selection. Previously scheduled posts can still incur Buffer delivery-status lookups. Keep `TECH_AI_DAILY_LIMIT` within the model's active project quota, allowing headroom for retries and other users of the key. [Gemini rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)

## Files

- `app/tech.py`, `app/tech_feeds.py` and `app/tech_media.py` implement the news desk, feed registry and image selection using existing repository modules.
- `app/ai.py`, `app/article.py`, `app/buffer.py` and `app/config.py` provide the provider, article access and Buffer extensions.
- `.github/workflows/news_bot.yml` runs the scheduled job and manual checks. `data/tech_image_permissions.json` records image rights.
- `requirements.txt`, `requirements-media.txt`, `.env.example` and `tests/test_tech.py` cover installation, configuration and verification.
