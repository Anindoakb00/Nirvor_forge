# Nirvor_forge — Jira Prescription Triage Panel

Atlassian Forge (UI Kit) app that adds a **"Nirvor prescription triage"** panel to Jira issues. Paste OCR prescription lines and they are matched against the Bangladesh medicine dataset (21,595 SKUs) by the companion `Nirvor_v_4` FastAPI service; the panel shows each line's generic/brand, strength, dosage form, and confidence.

**Canonical architecture, deployment, and judge instructions: [`../ARCHITECTURE.md`](../ARCHITECTURE.md)** — read that first. This file is only the Forge-side quickstart.

## Quickstart

```powershell
# 1. Deploy Nirvor_v_4 first and note its PUBLIC HTTPS URL (Forge cannot reach localhost)
# 2. Point the resolver at it (same host must be in manifest.yml egress allow-list):
forge variables set --environment development NIRVOR_TRIAGE_API_URL https://<your-host>
#    ... edit manifest.yml permissions.external.fetch.backend to the same host ...

# 3. Validate, deploy, (re)install — reinstall is REQUIRED after egress/scope changes:
forge lint
forge deploy --non-interactive -e development
forge install --non-interactive --upgrade --site <site> --product jira -e development

# 4. Local development:
forge tunnel        # hot-reloads code; manifest changes need a redeploy + tunnel restart
npm run lint        # eslint src/**/*
```

Frontend: `src/frontend/index.jsx` (UI Kit only). Backend resolver: `src/resolvers/index.js` (`triagePrescription` proxies to `POST /api/forge/triage`; no payload logging). Shared ML engine: `src/ml/ml_engine/` (see `../ARCHITECTURE.md`).

## NCT clinical workflow

NCT-1 is the encounter hub: paste a Bangla/English voice, PDF, or note extract and use **Summarize to Chief Complaint**. The resolver tries `/api/intake/summarize` first and labels a deterministic local fallback when that endpoint is unavailable. Prescription medicines and **Doctor advice / follow-up instructions** are stored separately, so advice is never sent to the medicine matcher.

The panel dispatches role-aware linked tickets: NCT-2 pharmacy safety, NCT-3 referral, conditional NCT-4 diagnostics/labs, and NCT-5 outbreak surveillance. Linked tickets inherit patient, ward, matched generic, conflict, ICD-10, and advice context; repeating dispatch reuses existing same-prefix links. The DSA captions identify the graph, sliding-window, and priority-queue operations used in the displayed clinical-review cues.

This release changes only code using existing `storage:app`, `read:jira-work`, `write:jira-work`, and `https://nirvor-forge.vercel.app` permissions. Therefore `forge deploy --non-interactive -e development` is sufficient; neither a manifest scope update nor `forge install --upgrade` is required.

## Support

Forge docs: https://developer.atlassian.com/platform/forge/
