# AGENTS.md

This file provides guidance to coding agents when working with code in this repository.

## Project Overview

**Sickle & Torch** is a landing page for a tabletop RPG rules expansion, with a mailing list signup. It is a pnpm monorepo. `README.md` has the commands and setup.

- `apps/web`: Next.js 16 static export (`output: 'export'`) on Firebase Hosting.
- `apps/mailing`: Python 3.13 Firebase Function `join_the_mob` (codebase `sickle-mailing`), which adds an address to a Mailgun list.
- `apps/fulfillment`: Python tools (uv workspace) for the Kickstarter's backers: digital downloads, print files, invoices. Dormant. It has its own `AGENTS.md` and `Makefile`, and stays out of Biome, the Docker images and `pnpm verify`.
- `infra/`: the deploy script.
- `docker/`, `compose.yaml`, `e2e/`: the local stack and its Playwright tests.

## Development Commands

Run from the root.

```bash
pnpm dev          # development server (http://localhost:3000)
pnpm build:web    # static export to apps/web/out
pnpm lint         # Biome lint
pnpm format       # Biome format
pnpm check        # Biome lint and format with auto-fix
pnpm test         # Vitest, then the Python tests (needs uv)
pnpm verify       # lint, types and unit tests
pnpm test:fulfillment # lint and tests of apps/fulfillment
pnpm stack:test   # browser tests in Docker
```

## Deployment

- `pnpm deploy:web`: verify, build, `firebase deploy --only hosting` (site `sickleandtorch`).
- `pnpm deploy:mailing`: verify, `firebase deploy --only functions:sickle-mailing`.

Both go through `infra/deploy.sh`, which stops when a file that is not in Git is missing (see `README.md`). Do not deploy unless the user asks for it.

## Code Style

This project uses **Biome** instead of ESLint/Prettier, configured in `biome.json` at the root:
- **Indentation**: 4 spaces
- **Line width**: 150 characters
- **Quotes**: Single quotes for JavaScript/TypeScript
- **Semicolons**: Always
- **Trailing commas**: ES5 style
- CSS Modules and Tailwind directives are enabled

Key Biome rules enforced:
- No parameter reassignment
- Use const assertions
- Self-closing elements required
- No unused template literals
- No inferrable types

Always run `pnpm check` before committing to auto-fix formatting and linting issues.

## Website (`apps/web`)

### Tech Stack
- **Framework**: Next.js 16 (App Router, Static Export)
- **Styling**: Tailwind CSS v4 with custom theme
- **Fonts**: Cambria + OldNewspaperTypes (local fonts)
- **Type Safety**: TypeScript with strict mode
- **Firebase**: callable functions with App Check (reCAPTCHA v3), set up in `src/lib/firebase.ts`
- **Validation**: Zod (available but not yet used)

### Static Export Configuration

`next.config.ts` sets `output: 'export'` and `images: { unoptimized: true }`. This means:
- No server-side rendering or API routes
- Use `<img>` tags instead of Next.js `<Image>`
- Output goes to `apps/web/out`

### Custom Theme System

The project uses Tailwind v4's `@theme` directive in `src/app/globals.css`:

**Color Palette:**
- `--color-void-bg`: rgba(139, 0, 0) (main background, dark red)
- `--color-void-panel`: #0f0f0f (panel background)
- `--color-gold-primary`: #c9a227 (primary accent)
- `--color-gold-dim`: #8a6e1c (secondary accent)
- `--color-torch-red`: #8b0000 (red accent)
- Text colors: `--color-text-main` (#f2f0e4) and `--color-text-muted` (#a0a0a0)

**Custom CSS Classes:**
- `.gold-gradient-text`: Gold metallic gradient text effect
- `.btn-fantasy`: Styled button with gold borders and hover effects
- `.separator-gold`: Horizontal gold gradient separator
- `.fantasy-card`: Card component with hover lift and glow effects
- `.glass-card`: Semi-transparent card with blur backdrop
- `.font-secondary`: Switches to Cambria font
- `.font-old-newspaper`: Switches to OldNewspaperTypes font

**Typography:**
- Primary font: Cambria (serif, loaded locally from `src/app/fonts/`)
- Display font: OldNewspaperTypes (used for h1 headings)
- Access via CSS variables: `var(--font-cambria)` and `var(--font-old-newspaper)`

### File Structure

```
apps/web/
├── src/app/
│   ├── layout.tsx          # Root layout with fonts, metadata and analytics
│   ├── page.tsx            # Landing page (single page site)
│   ├── globals.css         # Tailwind imports and custom theme
│   └── fonts/              # Local font files (.woff2), not in Git
├── src/components/
│   ├── Section.tsx         # Page section wrapper
│   ├── Headline.tsx        # Main headline styling
│   ├── SectionHeader.tsx   # Section title component
│   ├── Divider.tsx         # Section divider with art
│   ├── InfoCard.tsx        # Feature info cards
│   ├── SystemCard.tsx      # RPG system cards (5e, Shadowdark, DCC)
│   ├── AdventureCard.tsx   # Adventure preview cards
│   ├── KickstarterModule.tsx # CTA with subscribe form
│   ├── SubscribeForm.tsx   # Email subscription form
│   └── SocialFollow.tsx    # Social media links
├── public/                 # Images, not in Git
└── test/                   # Vitest
```

`@/*` means `apps/web/src/*`.

### Images and fonts
- Images are in `apps/web/public`; use `<img src="/image.png">`.
- Fonts: add to `src/app/fonts/`, import in `layout.tsx` with `next/font/local`, apply through the CSS variables in `globals.css`.

## Mailing function (`apps/mailing`)

- `main.py`: validates the address (`email-validator`), looks it up in the list `mob@sickleandtorch.com`, adds it when new and sends the confirmation template. It enforces App Check and runs in `us-central1`.
- `requirements.txt`: Python dependencies.
- `templates/`: the confirmation email. Mailgun holds the copy that is sent.
- `tests/`: `unittest` with mocked `requests`. They must never reach Mailgun. They are left out of the deploy.
- `.env` (not in Git): `MAILGUN_API_KEY`, `SERVICE_ACCOUNT`.

## Fulfillment (`apps/fulfillment`)

- Read `apps/fulfillment/AGENTS.md` before working there.
- Never run its console scripts or its send, upload or invoice `make` targets: they reach real backers and accounts.
- `data/inputs/` of `digital-downloads` and `invoicing` holds backers' names and addresses. It is not in Git; keep it that way. The tools' history was joined to this one in December 2026 without those files.

## Dependencies

Versions live in the catalog in `pnpm-workspace.yaml`; a `package.json` says `catalog:`.

```bash
pnpm --filter sickle-n-torch add <package>
```

## Tests

New behaviour comes with a test: website logic in `apps/web/test/`, function logic in `apps/mailing/tests/`, what a visitor does in `e2e/`.
