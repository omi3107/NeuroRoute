# SPEC-08 — Frontend (three-panel chat UI + Benchmarks)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §5 (D3, D5)
> Depends on: SPEC-01 (`/v1/infer/stream` events). Benchmarks page needs SPEC-06 outputs. Uploads need SPEC-04. App keys need SPEC-05.

## Problem Statement

UX is 15% of the score and the demo another 10%. Judges must *see* NeuroRoute think: why a path was chosen, what it cost, when it escalated. A JSON response in a terminal doesn't show that.

## Solution

A polished React chat app with three panels:
- **Left** (collapsible): new chat, chat history (this session), app switcher (AR assistant / VentureXR tutor / support bot), Benchmarks page link, Settings (budget or Auto mode).
- **Middle:** chat with uploads (image/audio/doc/code); under each answer a collapsible **"How NeuroRoute thought"** strip with live steps, reasons, confidence badge, cost and time.
- **Right:** live **React Flow plan graph** (nodes light up as they run; escalations appear as new branches) + **live metrics** (cost, latency, confidence, tokens, savings vs fixed pipeline).
- **Benchmarks page:** cost-vs-accuracy chart, calibration plot, metrics table from SPEC-06.

## User Stories

1. As a demo viewer, I want to type a question and see the answer stream in, so that the app feels fast.
2. As a demo viewer, I want to watch the plan graph light up node by node, so that I see the routing happen.
3. As a demo viewer, I want escalations to appear as a new branch with the reason, so that I see why it spent more.
4. As a demo viewer, I want a "How NeuroRoute thought" strip under each answer listing steps, reasons, confidence, cost and time, so that every decision is explained.
5. As a demo viewer, I want a confidence badge (green/amber/red) and a clear "low confidence" warning, so that trust is obvious.
6. As a demo viewer, I want live metrics (cost, latency, tokens, confidence, savings vs always-large), so that impact is visible per request.
7. As a demo viewer, I want to switch between the three apps, so that I see one gateway serving different products.
8. As a demo viewer, I want to set a budget or leave Auto mode on, so that I can see the budget stop in action.
9. As a demo viewer, I want to upload an image, audio clip, document or paste code, so that multimodal routing can be demoed.
10. As a demo viewer, I want citations in answers to be clickable/expandable to the source text, so that RAG is checkable.
11. As a demo viewer, I want a Benchmarks page with the cost-vs-accuracy chart, calibration plot and table, so that the proof is in the app.
12. As a demo viewer, I want example prompt chips (easy / medium / high-risk) for each app, so that the demo runs smoothly.
13. As a user, I want the left panel to slide away, so that the chat has room on small screens.
14. As a user, I want chat history for the current session in the left panel, so that I can go back to earlier answers and their graphs.
15. As a user, I want a clear error message and a retry button if the backend is asleep or errors, so that a cold start doesn't look broken.
16. As a user, I want a "waking the server…" state when the first request is slow, so that the cold start is explained.
17. As the developer, I want one pure event reducer that turns SSE events into chat + graph + metrics state, so that the logic is testable without a browser.
18. As the developer, I want the backend URL and demo app keys from Vite env vars, so that local and Vercel builds differ only by config.
19. As the developer, I want the frontend deployed to Vercel, so that judges can open a link.

## Implementation Decisions

- **Stack (D5):** React + Vite + TypeScript + Tailwind + shadcn/ui + React Flow + Recharts + Framer Motion. Live updates via SSE (fetch-based reader, since the stream endpoint is POST).
- **State:** one reducer `(state, event) → state` keyed by request id; components are views of it. Event types exactly as SPEC-01's SSE contract.
- **Graph layout:** nodes placed by plan order (simple layered layout, e.g. dagre or manual columns); status colours: pending / running / done / failed / skipped; escalation plans appended as a new column with a labelled edge.
- **Savings metric:** shadow cost of this request vs estimated always-large cost (computed from the same token counts at large-tier price) — labelled "estimate".
- **Benchmarks page:** reads exported JSON from SPEC-06 (bundled at build time or fetched from a backend endpoint returning the latest eval summary).
- **History:** in memory for the session (no server-side chat storage).
- **Auth:** demo key per app from env; never a real provider key in the frontend.

## Testing Decisions

- **Vitest on the event reducer only** (agreed with the user, 4 Dec): event sequences → expected chat/graph/metrics state, incl. escalation branch, low-confidence final, error event.
- Visual checks by hand in the browser (and screenshots for the README).
- **Prior art:** none in frontend yet; SPEC-01 SSE contract tests define the event shapes.

## Out of Scope

- User accounts, server-side chat storage, mobile app, i18n.
- Admin UI for keys or documents.

## Further Notes

- REVIEW §5 suggests dropping Framer Motion and history if short on time; D5/D17 keep them, so they are separate late tickets.

## Glossary

- **React Flow:** a React library for drawing node graphs.
- **Reducer:** a pure function that takes the current state + an event and returns the new state.
- **Vitest:** a fast test runner for Vite projects.
- **shadcn/ui:** ready-made, good-looking React components you copy into the project.
- **Recharts:** a React chart library.
- **Framer Motion:** a React animation library.
