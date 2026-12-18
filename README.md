# Nirvor — Clinical Prescription Triage for Atlassian Codegeist

**Nirvor** pairs a Jira issue panel (`Nirvor_forge/`) with a FastAPI clinical prescription triage backend and web dashboard (`Nirvor_v_4/`) backed by a 21,595-row Bangladesh medicine dataset.

- **Live Web Dashboard & API:** https://nirvor-forge.vercel.app
- **Health Check Endpoint:** https://nirvor-forge.vercel.app/api/forge/health
- **Architecture Overview:** See [ARCHITECTURE.md](./ARCHITECTURE.md)

## Repository Structure

- **`Nirvor_forge/`**: Atlassian Forge Jira issue panel (`jira:issuePanel`, key `nirvor-forge-hello-world-issue-panel`, v3.0.0) built with `@forge/react` and Atlassian Design System components. Provides prescription text input, sample loading, `All / Matched / Needs Review` filtering, confidence indicators, and expandable alternative medicine suggestions inside Jira issues.
- **`Nirvor_v_4/`**: FastAPI backend (`GET /healthz`, `GET /api/forge/health`, `POST /api/forge/triage`, and `/docs`) plus a standalone web workspace (`Triage workspace` and `System status` views) and bundled `src/ml/` matching engine and datasets (`21,595` medicine records).
- **`ARCHITECTURE.md`**: High-level monorepo design and integration notes.

## End-to-End Verification (`NCT-1` on `one-atlas-ybyx.atlassian.net`)

Verified live from the **Nirvor Clinical Triage** panel (`Nirvor_forge DEV`) on Jira issue **NCT-1** (`Patient Intake Triage - NCT Test`) connected to `https://nirvor-forge.vercel.app`:

- **Dataset & Readiness:** `/api/forge/health` confirmed `ready: true` with `21,595` rows loaded; Jira panel status displayed `Ready` with `4 total` lines processed (`3 matched`, `1 needs review`).
- **Sample Triage Results:**
  - `Tab. Seclo 20mg` -> **Omeprazole (Seclo)** (Square Pharmaceuticals Ltd., 20 mg · Capsule (Delayed Release)) — **93%** confidence (`Matched · via brand`, with alternatives shown).
  - `Napa Extra 500mg` -> **Paracetamol + Caffeine (Napa Extra)** (Beximco Pharmaceuticals Ltd., 500 mg + 65 mg · Tablet) — **98%** confidence (`Matched · via brand`, with alternatives shown).
  - `Monas 10mg` -> **Montelukast Sodium (Monas)** (ACME Laboratories Ltd., 10 mg · Tablet) — **95%** confidence (`Matched · via brand`, with alternatives shown).
  - `zzqqxx` -> **Unknown** — **0%** confidence (`Needs review · no candidate above similarity floor`).
