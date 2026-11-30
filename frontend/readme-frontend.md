# Frontend

React + Vite frontend for the webpf portfolio.

## Prerequisite

- Node.js 18+ with npm installed on your machine.
- Backend running at `http://127.0.0.1:8000` (only needed for the chatbot, contact form, and health status). All page content is built into the frontend and needs no backend.

## Local setup

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

## Environment

- `VITE_API_BASE_URL` — backend URL (default: `http://127.0.0.1:8000`)

For production on Vercel, set `VITE_API_BASE_URL` to your Render backend URL.

## Layout

The portfolio content and chatbot panel are shown side by side in equal-width columns on desktop. The chatbot is always visible to encourage visitors to interact with it.

## Editing content

All website text lives in typed files in `src/content/`:

- `profile.ts`: name, title, location, profile links.
- `experience.ts`: roles, skills, education, honors.
- `projects.ts`: projects.
- `home.ts` and `pages.ts`: page wording.

Run `npm test` after editing; `content.test.ts` catches common mistakes.

## Build

`npm run build` builds the site and pre-renders every page (see `scripts/prerender.mjs`).
Use it, not plain `vite build`, so deployed pages contain their full HTML.

## Quality checks (also run in CI)

```bash
npm run lint          # eslint
npm run format:check  # prettier (npm run format to fix)
npm run typecheck     # tsc
npx vitest run --coverage
```
