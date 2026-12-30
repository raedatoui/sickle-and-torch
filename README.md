# Sickle & Torch

This is the companion site for **Sickle & Torch**, a tabletop RPG rules expansion compatible with 5e, Shadowdark, and Dungeon Crawl Classics.

**[Check out the Kickstarter Campaign](https://www.kickstarter.com/projects/loreplaypress/1466325150)**
**[Official Website](https://sickleandtorch.com)**

---

## Project Structure

This repository is a monorepo containing the website, the backend mailing list service and the backer fulfillment tools.

### 1. Website (`apps/web`)

The landing page is a static site designed to showcase the project and collect email signups.

*   **Framework:** [Next.js 16](https://nextjs.org/) (App Router)
*   **Language:** TypeScript
*   **Styling:** [Tailwind CSS v4](https://tailwindcss.com/)
*   **Tooling:** [Biome](https://biomejs.dev/) for linting and formatting.
*   **Hosting:** Deployed as a static export (`output: 'export'`) to **Firebase Hosting**.

### 2. Mailing List Service (`apps/mailing`)

The backend service handles email validation, subscription management, and notifications.

*   **Runtime:** Python (Firebase Cloud Functions 2nd Gen)
*   **Email Provider:** Mailgun API
*   **Validation:** `email-validator`
*   **Configuration:** Environment variables managed via `.env` (local) and Firebase configuration (production).

**Implementation Details:**
The service receives requests from the frontend, sanitizes and validates the email address, checks against the Mailgun mailing list, and handles the subscription process. It also sends a confirmation email to the user.

**Key Files:**
*   `apps/mailing/main.py`: Main function logic.
*   `apps/mailing/.env`: Local environment variables (API keys, etc.).

---

## Integration: Frontend to Backend

The frontend communicates with the mailing list service via **Firebase Callable Functions**, which provides a secure, structured way to bridge the two:

1.  **Authentication & Security:** The frontend uses **Firebase App Check** (with reCAPTCHA v3) to ensure only our authorized website can trigger the function.
2.  **The Call:** Inside `SubscribeForm.tsx`, we use the `httpsCallable` SDK method to invoke the `join_the_mob` function by name.
3.  **The Payload:** The frontend sends a JSON object containing the `email`, which the Python backend receives, validates, and processes via the Mailgun API.
4.  **The Response:** The Python function returns a structured JSON response (status codes and messages) that the React component uses to update the UI state (e.g., showing "JOINED!" or "Invalid email").

### 3. Fulfillment (`apps/fulfillment`)

Python command-line tools for the Kickstarter's backers: digital downloads, print files and PayPal invoices. It is a uv workspace with its own `Makefile`, and nothing here deploys it. Its commands reach real backers and accounts: read `apps/fulfillment/AGENTS.md` first.

---

## Commands

Needs Node 26.15.1 (`.nvmrc`), pnpm 12.31.0 and [uv](https://docs.astral.sh/uv/) for the Python tests. Run everything from the root.

| Command | What it does |
|---|---|
| `pnpm install` | Installs the Node dependencies |
| `pnpm dev` | Website at http://localhost:3000 |
| `pnpm build:web` | Static export to `apps/web/out` |
| `pnpm check` | Lint and format, with fixes |
| `pnpm test` | Vitest for the website, unittest for the function. No call reaches Mailgun |
| `pnpm test:fulfillment` | Lint and tests of the fulfillment tools. Not part of `pnpm verify`, so they never hold up a deploy |
| `pnpm verify` | Lint, types and unit tests. Every deploy runs this first |
| `pnpm stack:up` | The website in Docker at http://sickleandtorch.localhost |
| `pnpm stack:down` | Stops it |
| `pnpm stack:test` | Browser tests in Docker |
| `pnpm deploy:web` | Website to Firebase Hosting, site `sickleandtorch` |
| `pnpm deploy:mailing` | The `sickle-mailing` function |

## Files that are not in Git

A deploy stops if one of these is missing:

- `apps/web/public/`: images.
- `apps/web/src/app/fonts/`: `Cambria.woff2` and `OldNewspaperTypes.woff2`.
- `apps/web/.env.local`: `NEXT_PUBLIC_FIREBASE_*` and `NEXT_PUBLIC_RECAPTCHA_SITE_KEY`.
- `apps/mailing/.env`: `MAILGUN_API_KEY` and `SERVICE_ACCOUNT`.

The fulfillment tools also need a `.env` in each of `apps/fulfillment/packages/{digital-downloads,invoicing,print}/`, and `data/inputs/` in the first two. Those two folders hold backers' names and addresses and must never be committed.

The Firebase CLI also needs a virtual environment to deploy the function:

```bash
python3.13 -m venv apps/mailing/venv
apps/mailing/venv/bin/pip install -r apps/mailing/requirements.txt
```

## Docker stack

`compose.yaml` builds the static export and serves it under the Hosting rules in `firebase.json`, without any cloud access. `pnpm stack:up` takes port 80, so stop another project's stack first. `pnpm stack:test` publishes no ports. The images and fonts must be in the checkout.

The function is not in the stack. Playwright answers its call, stands in for the reCAPTCHA script, and blocks App Check, analytics and every other outside request.

A pass does not prove that the function runs, that App Check accepts the site, that Mailgun answers, or that the real `.env.local` values are right.
