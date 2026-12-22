<div align="center">

# 🏥 Nirvor_forge

**Role-Aware Clinical Triage, Deterministic Safety Checks & Automated Departmental Routing Inside Jira**

![Atlassian Forge](https://img.shields.io/badge/Atlassian%20Forge-v6.3.0%20(development)-0052CC?style=for-the-badge&logo=atlassian&logoColor=white)
![Jira Cloud](https://img.shields.io/badge/Jira%20Cloud-NCT%20Workflow-2684FF?style=for-the-badge&logo=jira&logoColor=white)
![Backend](https://img.shields.io/badge/Backend-FastAPI%20on%20Vercel-000000?style=for-the-badge&logo=vercel&logoColor=white)
![AI Hook](https://img.shields.io/badge/Intake%20AI-Meta%20Spark%20%2B%20Fallback-6B4FBB?style=for-the-badge)
![ESLint](https://img.shields.io/badge/ESLint-Exit%200-4B32C3?style=for-the-badge&logo=eslint&logoColor=white)

*From unstructured patient intake to safe, auditable, five-department clinical hand-offs — without leaving Jira.*

[Workflow](#-end-to-end-clinical-workflow-nct-1--nct-5) • [Architecture](#-system-architecture-forge--vercel) • [Versions](#-version--component-matrix) • [DSA](#-dsa-transparency) • [Demo Guide](#-step-by-step-demo-workflow-nct-1--nct-5) • [Setup & Deploy](#-local-setup--deployment)

</div>

---

## 📌 Why Nirvor_forge?

In busy clinics and hospital wards, handwritten prescriptions, unstructured Bangla/English patient notes, and fragmented departmental hand-offs create preventable safety risks:
- Missed high-severity drug–drug interactions.
- Free-text clinical advice (e.g., *"Drink plenty of water"*) mistakenly parsed as unknown medications (`Unknown 0%`).
- Delayed hand-offs between intake, pharmacy, specialists, diagnostics, and ward surveillance.

**Nirvor_forge** turns a standard Jira project (**`Nirvor Clinical Triage` / `NCT`**) into a single, role-aware clinical pipeline powered by **Atlassian Forge** on the frontend/orchestration layer and **FastAPI on Vercel** on the AI & ML backend.

---

## 🏗 System Architecture (Forge + Vercel)

```text
+-----------------------------------------------------------------------+
|                         JIRA CLOUD (NCT Project)                      |
|   NCT-1 (Hub)  ->  NCT-2 (Pharmacy) | NCT-3 (Referral) | NCT-4 (Labs) |
|                                     | NCT-5 (Outbreak Watch)          |
+-----------------------------------+-----------------------------------+
                                    |
                          Atlassian Forge UI Kit
                     (src/frontend/index.jsx, v6.3.0)
                                    |
                        Forge Resolvers & Storage
             (src/resolvers/index.js  |  @forge/kvs drafts)
       +----------------------------+----------------------------+
       |                            |                            |
 Jira REST API               Triage / ML Engine          Intake Summarizer
 (read/write:jira-work)      (triagePrescription)       (summarizeIntake, 8s)
 Audit logs & Relates links                                      |
                                                                 v
                                                  +-----------------------------+
                                                  |   FastAPI Backend (Vercel)  |
                                                  | nirvor-forge.vercel.app     |
                                                  |                             |
                                                  | POST /api/intake/summarize  |
                                                  |  -> META_SPARK_API_KEY      |
                                                  |  -> provenance: meta_spark  |
                                                  |     or local_fallback       |
                                                  +-----------------------------+
```

### Why Forge?
- **Native to Jira:** Lives directly inside the issue view using `@forge/react` UI Kit—no external dashboards required during triage.
- **Role-Aware Rendering:** One app bundle adapts its UI dynamically across `NCT-1`–`NCT-5` via `getIssueContext` (reading `summary`, `labels`, and `issuelinks`).
- **Built-In Persistence:** Uses `@forge/kvs` to save per-issue Rx drafts and separated Doctor Advice across reloads.
- **Permission-Safe:** Reuses existing `read:jira-work` and `write:jira-work` scopes with no extra `manifest.yml` scope expansion needed for `v6.3.0`.

### Why Vercel (FastAPI Backend)?
- **Secret Isolation:** `META_SPARK_API_KEY` stays strictly in Vercel Environment Variables—not exposed in the Forge client bundle.
- **Resilient Fallback:** `summarizeIntake` enforces an 8-second `AbortController` timeout. If the backend endpoint or key is unavailable, it degrades cleanly to a deterministic extractor and labels provenance clearly (`meta_spark` / `backend_ai` vs `local_fallback`).

---

## 🔄 End-to-End Clinical Workflow (`NCT-1` → `NCT-5`)

| Ticket | Role | Primary Purpose | Key Actions / Safeguards |
| :--- | :--- | :--- | :--- |
| **`NCT-1`** | `hub` | **Encounter Hub (Rx Pad & Triage)** | Patient Intake → Chief Complaint summary, editable Rx Pad, isolated Doctor Advice, ML + DSA output, Jira audit log, deduplicated dispatch, live **Encounter Rollup** |
| **`NCT-2`** | `pharmacy` | **Pharmacy Safety & Substitution** | Parent `NCT-1` link, flagged drug interactions & unverified lines, verification checklist, **Post Verification Note** (Rx Pad collapsed) |
| **`NCT-3`** | `referral` | **Specialist Referral** | Parent `NCT-1` link, target department & ICD-10 routing rationale, consult intake checklist |
| **`NCT-4`** | `diagnostics` | **Diagnostics & Lab Orders** | Parent `NCT-1` link, suggested baseline labs (e.g., CBC/NS1 for `A90`, CK/LFT for statin + macrolide), **Mark Labs Requested** |
| **`NCT-5`** | `outbreak` | **Ward Surveillance / Outbreak Watch** | Strictly gated on active spikes (`> 0`), spike details, ward escalation checklist |

---

## 📊 Version & Component Matrix

| Component / Version | Where It Runs | Responsibility | Notes |
| :--- | :--- | :--- | :--- |
| **`Nirvor_forge` `v6.3.0`** | Atlassian Forge (`development`) | Role-aware issue panel, KVS drafts, intake hook, Doctor Advice isolation, DSA captions, audit logging, deduplicated dispatch | Deployed via `forge deploy --non-interactive -e development`; no `forge install --upgrade` required |
| **Forge Resolvers** | `src/resolvers/index.js` | `triagePrescription`, `applyTriageToJira`, `suggestMedicines`, `normalizeGenerics`, `getRxDraft`, `saveRxDraft`, `createLinkedTickets`, `getIssueContext`, `summarizeIntake` | Preserves all core resolvers while adding role detection & intake summarization |
| **Forge UI Kit Panel** | `src/frontend/index.jsx` | Renders Hub, Pharmacy, Referral, Diagnostics, and Outbreak views from `getIssueContext` | ESLint clean (`npx eslint "src/**/*"`) |
| **Vercel FastAPI Service** | `https://nirvor-forge.vercel.app` | Serves `POST /api/intake/summarize` and clinical triage API hooks | Reads `META_SPARK_API_KEY`, `META_SPARK_API_URL`, `META_SPARK_MODEL` server-side |

---

## 🧠 DSA Transparency

Every clinical warning surfaces the exact underlying data structure directly in the UI:

| Clinical Output | Underlying Algorithm / Data Structure | UI Caption |
| :--- | :--- | :--- |
| **Drug interaction warnings** | Graph scan (adjacency list / BFS) | `Graph scan (adjacency list / BFS)` |
| **Ward outbreak monitor** | Sliding-window spike detector (`deque` + `Counter` + `heapq`) | `Sliding-window spike detector (deque + Counter + heapq)` |
| **Recommended review order** | Priority queue (`heapq`) | `Priority queue (heapq) — unknown/low-confidence & high-risk first` |

---

## 🎬 Step-by-Step Demo Workflow (`NCT-1` → `NCT-5`)

1. **Board Prep:** Open **Nirvor Clinical Triage (`NCT`)** and click **Clear filters** so all 5 tickets (`NCT-1`–`NCT-5`) are visible in **To Do**.
2. **`NCT-1` — Encounter Hub:**
   - **Patient Intake:** Paste `Fever and body ache for 3 days, rule out dengue.` (or `রোগীর ৩ দিন ধরে জ্বর ও শরীর ব্যথা, ডেঙ্গু সন্দেহ।`) → click **Summarize to Chief Complaint**.
   - **Rx Prescription Pad:** Enter `Tab. Seclo 20mg`, `Napa Extra 500mg`, `Monas 10mg` (or click **Load sample**); set **ICD-10** to `A90`.
   - **Doctor advice (separate field):** Enter `Drink plenty of water`.
   - Click **Run triage** → verify advice does **not** appear under `Unknown 0%` and all three DSA captions render.
   - Click **Log to Jira** → confirm the new comment under **Activity → Comments** includes **Doctor advice**.
   - Click **Dispatch to Departments** twice → confirm no duplicate `NCT-*` tickets are created and **Encounter Rollup** updates.
3. **`NCT-2` — Pharmacy Safety & Substitution:** Click **`NCT-2`** from the Encounter Rollup (or board), review flagged interactions/lines, check off items, enter `Verified salt/generic, dose confirmed, interaction flagged for pharmacist review.`, and click **Post Verification Note**.
4. **`NCT-3` — Specialist Referral:** Return to **`NCT-1`**, open **`NCT-3`**, and review target department / `A90` routing rationale and consult checklist.
5. **`NCT-4` — Diagnostics & Lab Orders:** Open **`NCT-4`**, review suggested baseline labs (e.g., CBC/NS1 or CK/LFT), and click **Mark Labs Requested**.
6. **`NCT-5` — Ward Surveillance / Outbreak Watch:** Open **`NCT-5`**, review ward spike context (gated on active spikes `> 0`) and escalation checklist, then return to **`NCT-1`** for the closing overview.

---

## ⚙️ Local Setup & Deployment

<details>
<summary><b>1. Forge App Lint & Deploy (Windows CMD / PowerShell)</b></summary>

```bat
cd C:\Users\Anindo\PycharmProjects\Nirvor_forge_v-2\Nirvor_forge
npx eslint "src/**/*"
forge lint
forge deploy --non-interactive -e development
```

> **Note:** If you hit a transient `Error: read ECONNRESET` during upload, retry with `--verbose` or briefly switch networks. `manifest.yml` scopes did not change for `v6.3.0`, so `forge install --upgrade` is not required.

</details>

<details>
<summary><b>2. Vercel Backend Environment Variables</b></summary>

Configure these in **Vercel → Settings → Environment Variables** (never commit secrets to Git):

| Variable | Required | Description |
| :--- | :--- | :--- |
| `META_SPARK_API_KEY` | For live AI | Enables `meta_spark` provenance in `POST /api/intake/summarize` |
| `META_SPARK_API_URL` | Optional | Defaults to `https://api.meta.ai/v1/chat/completions` |
| `META_SPARK_MODEL` | Optional | Defaults to `muse-spark-1.3` |
| `NIRVOR_TRIAGE_API_URL` | Forge env | Base backend URL used by `summarizeIntake` (defaults to `https://nirvor-forge.vercel.app`) |

</details>

---

## 🛠 Key Engineering Safeguards

- **Doctor Advice Isolation:** Stored separately in `@forge/kvs`, appended to the Jira audit comment via `applyTriageToJira`, and excluded from `triagePrescription` / OCR drug matching.
- **Linked-Ticket Deduplication:** `createLinkedTickets` checks existing linked-issue prefixes before creating child tickets, so repeated Dispatch clicks are idempotent.
- **Graceful Degradation:** Missing or slow backend AI endpoints fall back to deterministic local extraction without breaking the clinical flow.

---

<div align="center">

Built for the **Atlassian Forge Hackathon** • Repo: [Anindoakb00/Nirvor_forge](https://github.com/Anindoakb00/Nirvor_forge)

</div>
