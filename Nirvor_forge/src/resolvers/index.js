import Resolver from '@forge/resolver';
import api, { route } from '@forge/api';
import { kvs } from '@forge/kvs';

const resolver = new Resolver();

// Kept from the original template so existing invokes keep working.
// Never log the request: it carries user/issue context and payload data.
resolver.define('getText', () => 'Hello, world!');

const errorResult = (error) => ({
  ok: false,
  error,
  matcher_ready: false,
  load_error: null,
  count: 0,
  entities: [],
});

// Best-effort POST to an /api/algo/* endpoint. Algo insights are additive:
// any failure (HTTP error, timeout, bad JSON) resolves to null here so the
// triage result still renders and the panel shows a safe fallback instead.
const fetchAlgo = async (baseUrl, path, body) => {
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timeoutId = controller ? setTimeout(() => controller.abort(), 8000) : null;
  try {
    const response = await fetch(`${baseUrl}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify(body || {}),
      ...(controller ? { signal: controller.signal } : {}),
    });
    if (!response.ok) {
      return null;
    }
    const parsed = await response.json().catch(() => null);
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  } finally {
    if (timeoutId) {
      clearTimeout(timeoutId);
    }
  }
};

// ---------------------------------------------------------------------------
// Outbreak history (Forge Key-Value Storage)
//
// The backend runs on serverless infrastructure and keeps no memory between
// requests, so the panel keeps the case history and sends it with each
// /api/algo/assess call (the backend's "stateless" outbreak mode).
//
// Storage layout: one KVS key holding { [issueKey]: { codes: [...], ts } }.
// Keying by issue means re-running triage on the same issue updates that
// issue's entry instead of counting the same patient twice.
// ---------------------------------------------------------------------------
const OUTBREAK_KEY = 'nirvor-outbreak-history-v1';
const MAX_TRACKED_ISSUES = 500; // keeps the stored value well under KVS size limits

// Accepts "A90, J18.9" or ["A90", "J18.9"]; returns unique upper-case codes.
const cleanIcd10Codes = (raw) => {
  const items = Array.isArray(raw) ? raw : (typeof raw === 'string' ? raw.split(/[,;\s]+/) : []);
  const codes = items
    .filter((item) => typeof item === 'string')
    .map((item) => item.trim().toUpperCase())
    .filter((item) => /^[A-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$/.test(item));
  return [...new Set(codes)].slice(0, 10);
};

// Intake is deliberately separate from medicine matching: free-form notes may
// contain care advice, which must never become an "Unknown" medicine line.
const localIntakeSummary = (text) => {
  const compact = String(text || '').replace(/\s+/g, ' ').trim();
  const duration = (compact.match(/\b(?:for|since)\s+[^,.!;]{1,50}/i) || [])[0] || '';
  const sentences = compact.split(/(?<=[.!?।])\s+/).filter(Boolean);
  const complaint = (sentences[0] || compact).slice(0, 240);
  return { chief_complaint: complaint, duration: duration.replace(/^for\s+/i, ''), provenance: 'local_fallback' };
};

// Uses the configured host when present, with the deployed demo host as a
// safe default. A failure is intentionally non-fatal because intake remains
// useful during an AI-service outage.
resolver.define('summarizeIntake', async (req) => {
  const payload = req.payload || {};
  const text = typeof payload.text === 'string' ? payload.text.trim().slice(0, 8000) : '';
  const language = typeof payload.language === 'string' ? payload.language.slice(0, 20) : 'auto';
  if (!text) return { ok: false, error: 'Provide a patient note to summarize.' };
  const baseUrl = (process.env.NIRVOR_TRIAGE_API_URL || 'https://nirvor-forge.vercel.app').trim().replace(/\/+$/, '');
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timeoutId = controller ? setTimeout(() => controller.abort(), 8000) : null;
  try {
    const response = await fetch(`${baseUrl}/api/intake/summarize`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ text, language }), ...(controller ? { signal: controller.signal } : {}),
    });
    const body = response.ok ? await response.json().catch(() => null) : null;
    if (body && typeof body.chief_complaint === 'string') {
      return { ok: true, chief_complaint: body.chief_complaint.slice(0, 240), duration: String(body.duration || '').slice(0, 80), provenance: body.provenance || 'backend_ai' };
    }
  } catch {
    // Return the deterministic summary below.
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }
  return { ok: true, ...localIntakeSummary(text) };
});

// Reads the stored history, records this issue's codes (if any) and returns the
// flattened event list the backend expects: [{ icd10_code, timestamp, region }].
// Any storage failure returns an empty history: outbreak signals are optional.
const updateOutbreakHistory = async (issueKey, codes) => {
  try {
    const stored = (await kvs.get(OUTBREAK_KEY)) || {};
    const history = stored && typeof stored === 'object' ? stored : {};
    if (issueKey && codes.length > 0) {
      history[issueKey] = { codes, ts: Date.now() / 1000 };
      // Drop the oldest issues once the cap is reached.
      const keys = Object.keys(history);
      if (keys.length > MAX_TRACKED_ISSUES) {
        keys
          .sort((a, b) => (history[a].ts || 0) - (history[b].ts || 0))
          .slice(0, keys.length - MAX_TRACKED_ISSUES)
          .forEach((key) => delete history[key]);
      }
      await kvs.set(OUTBREAK_KEY, history);
    }
    return Object.values(history).flatMap((entry) => (
      Array.isArray(entry && entry.codes)
        ? entry.codes.map((code) => ({ icd10_code: code, timestamp: entry.ts, region: 'default' }))
        : []
    ));
  } catch {
    return [];
  }
};

// Older backend deployments have no /api/algo/assess. This rebuilds a similar
// result from the three original endpoints so the panel keeps working until
// the backend is redeployed.
const legacyAlgoInsights = async (baseUrl, entities) => {
  const generics = [...new Set(entities
    .filter((entity) => entity && entity.status === 'matched'
      && typeof entity.generic_name === 'string'
      && entity.generic_name.trim()
      && entity.generic_name.trim().toLowerCase() !== 'unknown')
    .map((entity) => entity.generic_name.trim()))];
  const cases = entities.map((entity, index) => ({
    id: (entity && typeof entity.input === 'string' && entity.input.trim())
      || `line-${index + 1}`,
    severity: entity && entity.status === 'matched' ? 'low' : 'high',
    confidence: entity && typeof entity.confidence === 'number' ? entity.confidence : 0,
    urgency: 'routine',
    status: entity && entity.status ? entity.status : 'unknown',
    generic_name: entity && typeof entity.generic_name === 'string'
      ? entity.generic_name : 'unknown',
  }));
  const [interactions, outbreak, routeResult] = await Promise.all([
    generics.length
      ? fetchAlgo(baseUrl, '/api/algo/interactions', { generics })
      : Promise.resolve({ ok: true, conflicts: [], count: 0, checked: 0, unknown: [] }),
    fetchAlgo(baseUrl, '/api/algo/outbreak', { top_k: 5, window_hours: 24 }),
    cases.length
      ? fetchAlgo(baseUrl, '/api/algo/route', { cases })
      : Promise.resolve(null),
  ]);
  return {
    available: Boolean(interactions),
    mode: 'legacy',
    interactions: interactions || { conflicts: [], count: 0, checked: 0, unknown: [] },
    duplicates: [],
    conditions: [],
    signals: outbreak && Array.isArray(outbreak.signals) ? outbreak.signals : [],
    queue: routeResult && Array.isArray(routeResult.queue) ? routeResult.queue : [],
    skipped: [],
    provenance: null,
    dataGaps: [],
  };
};

// Calls POST /api/forge/triage on Nirvor_v_4. Always resolves with a structured
// result ({ ok, entities, ... } or { ok: false, error, ... }) so the issue panel
// can show an error instead of sitting on "Loading..." forever.
resolver.define('triagePrescription', async (req) => {
  const { text, lines, top_k: topK, icd10_codes: rawCodes } = req.payload || {};
  // Optional ICD-10 codes typed into the panel (until the ICD-10 matcher is wired).
  const icd10Codes = cleanIcd10Codes(rawCodes);

  // Read per-invoke so a `forge variables set` takes effect on the next cold
  // start without a code change; trim whitespace and trailing slashes so
  // "https://host/" does not become "https://host//api/forge/triage".
  const baseUrl = (process.env.NIRVOR_TRIAGE_API_URL || '').trim().replace(/\/+$/, '');
  if (!baseUrl) {
    return errorResult(
      'NIRVOR_TRIAGE_API_URL is not set. Run: forge variables set '
        + 'NIRVOR_TRIAGE_API_URL <Nirvor_v_4 base URL>, then redeploy.',
    );
  }

  const cleanText = typeof text === 'string' ? text.trim() : '';
  const cleanLines = Array.isArray(lines)
    ? lines.filter((line) => typeof line === 'string' && line.trim()).map((line) => line.trim())
    : [];
  if (!cleanText && cleanLines.length === 0) {
    return errorResult('Provide prescription text or lines to triage.');
  }
  let cleanTopK = 3;
  if (topK !== undefined && topK !== null) {
    const parsed = Number.parseInt(topK, 10);
    if (Number.isFinite(parsed)) {
      cleanTopK = Math.min(10, Math.max(1, parsed));
    }
  }

  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timeoutId = controller ? setTimeout(() => controller.abort(), 15000) : null;
  try {
    const response = await fetch(`${baseUrl}/api/forge/triage`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ text: cleanText || undefined, lines: cleanLines.length ? cleanLines : undefined, top_k: cleanTopK }),
      ...(controller ? { signal: controller.signal } : {}),
    });

    if (!response.ok) {
      const detail = await response.text().catch(() => '');
      return errorResult(
        `Triage API returned HTTP ${response.status}${detail ? `: ${detail.slice(0, 200)}` : ''}`,
      );
    }

    let body;
    try {
      body = await response.json();
    } catch {
      return errorResult(`Triage API returned invalid JSON (HTTP ${response.status}).`);
    }
    if (!body || typeof body !== 'object') {
      return errorResult('Triage API returned an unexpected response.');
    }
    const entities = Array.isArray(body.entities) ? body.entities : [];

    // DSA insights: a single POST /api/algo/assess does the verification gate,
    // interaction and duplicate-ingredient checks, ICD-10 links and referral
    // routes, the reasoned review queue and Poisson outbreak signals over the
    // stored history. It is best-effort: if it fails (for example an older
    // backend without /assess), the legacy three-call path runs instead, and an
    // algo outage never breaks the triage result itself.
    const issueKey = req.context && req.context.extension && req.context.extension.issue
      ? req.context.extension.issue.key
      : null;
    const history = await updateOutbreakHistory(issueKey, icd10Codes);
    const assessed = await fetchAlgo(baseUrl, '/api/algo/assess', {
      entities,
      icd10_codes: icd10Codes,
      history,
      window_hours: 24 * 7, // weekly windows suit low case volumes
      baseline_windows: 3,
      top_k: 5,
    });
    const algo = assessed && assessed.ok === true
      ? {
        available: true,
        mode: 'assess',
        interactions: assessed.interactions || { conflicts: [], count: 0, checked: 0, unknown: [] },
        duplicates: Array.isArray(assessed.duplicates) ? assessed.duplicates : [],
        conditions: Array.isArray(assessed.conditions) ? assessed.conditions : [],
        signals: assessed.outbreak && Array.isArray(assessed.outbreak.signals)
          ? assessed.outbreak.signals : [],
        queue: Array.isArray(assessed.queue) ? assessed.queue : [],
        skipped: Array.isArray(assessed.skipped_unverified) ? assessed.skipped_unverified : [],
        provenance: assessed.provenance || null,
        dataGaps: Array.isArray(assessed.data_gaps) ? assessed.data_gaps : [],
        trackedCases: history.length,
      }
      : await legacyAlgoInsights(baseUrl, entities);

    return {
      ok: Boolean(body.ok),
      error: body.ok ? undefined : (body.error || 'Triage API reported an error.'),
      matcher_ready: body.matcher_ready,
      load_error: body.load_error,
      count: body.count ?? entities.length,
      entities,
      algo,
    };
  } catch (err) {
    const message = err && err.message ? err.message : String(err);
    return errorResult(
      `Could not reach the Nirvor_v_4 triage API (${message}). `
        + 'Check NIRVOR_TRIAGE_API_URL and the manifest egress allow-list.',
    );
  } finally {
    if (timeoutId) {
      clearTimeout(timeoutId);
    }
  }
});

// ---------------------------------------------------------------------------
// Jira write-back (applyTriageToJira)
//
// Posts a concise audit-log comment on the issue and merges non-destructive
// risk labels. Called from the panel's "Log to Jira" button with a summary
// the frontend builds from the last triage result, so this action never
// re-runs triage and never touches the outbreak history (no double-counting:
// only triagePrescription writes `nirvor-outbreak-history-v1`).
//
// Auth model: the write goes out asApp() so the comment reads as an app
// audit entry. The issue GET below doubles as the authorization check: an
// inaccessible or missing issue returns { ok: false } before anything is
// written. Requires the `write:jira-work` scope (manifest), hence a redeploy
// plus `forge install --upgrade` after this ships.
// ---------------------------------------------------------------------------

// Risk labels applied by applyTriageToJira. Kept in one place so the comment
// text and the labels it describes cannot drift apart.
const LABEL_NEEDS_REVIEW = 'needs-pharmacist-review';
const LABEL_INTERACTION_HIGH = 'interaction-high';

// One ADF paragraph node; keeps the comment builder below readable.
const adfParagraph = (text) => ({
  type: 'paragraph',
  content: [{ type: 'text', text: String(text) }],
});

// Builds the concise audit-log comment from the frontend summary. Truncates
// each list so a large triage run cannot produce an oversized comment.
const buildAuditComment = (summary) => {
  const lines = ['Nirvor triage audit log (demo reference data — verify before clinical use).'];
  const matched = Array.isArray(summary.matched) ? summary.matched : [];
  if (matched.length > 0) {
    const names = matched.slice(0, 10).map((item) => String(item));
    lines.push(`Matched (${matched.length}): ${names.join('; ')}${matched.length > 10 ? ' …' : ''}`);
  } else {
    lines.push('Matched: none.');
  }
  const conflicts = Array.isArray(summary.highConflicts) ? summary.highConflicts : [];
  if (conflicts.length > 0) {
    const names = conflicts.slice(0, 5).map((item) => String(item));
    lines.push(`High-severity interactions (${conflicts.length}): ${names.join('; ')}${conflicts.length > 5 ? ' …' : ''}`);
  } else {
    lines.push('High-severity interactions: none.');
  }
  const unverified = Array.isArray(summary.unverified) ? summary.unverified : [];
  if (unverified.length > 0) {
    const names = unverified.slice(0, 10).map((item) => String(item));
    lines.push(`Unverified lines (${unverified.length}): ${names.join('; ')}${unverified.length > 10 ? ' …' : ''}`);
  } else {
    lines.push('Unverified lines: none.');
  }
  const conditions = Array.isArray(summary.conditions) ? summary.conditions : [];
  if (conditions.length > 0) {
    const names = conditions.slice(0, 5).map((item) => String(item));
    lines.push(`ICD-10 / routing (${conditions.length}): ${names.join('; ')}${conditions.length > 5 ? ' …' : ''}`);
  } else {
    lines.push('ICD-10 / routing: none supplied.');
  }
  if (summary.demoData) {
    lines.push('Provenance: findings include fixture_demo placeholder data (not clinically sourced).');
  } else if (summary.provenanceNotice) {
    lines.push(`Provenance: ${String(summary.provenanceNotice).slice(0, 200)}`);
  }
  if (typeof summary.doctorAdvice === 'string' && summary.doctorAdvice.trim()) {
    lines.push(`Doctor advice / follow-up: ${summary.doctorAdvice.trim().slice(0, 500)}`);
  }
  return {
    version: 1,
    type: 'doc',
    content: lines.map(adfParagraph),
  };
};

// Small wrapper around requestJira: parses JSON safely and surfaces HTTP
// failures as { ok: false } shapes instead of throwing to the caller.
const callJira = async (jiraRoute, options) => {
  let response;
  try {
    response = await api.asApp().requestJira(jiraRoute, options);
  } catch (err) {
    const message = err && err.message ? err.message : String(err);
    return { ok: false, error: `Jira request failed (${message}).` };
  }
  let body = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (!response.ok) {
    const detail = body && (body.errorMessages || body.message)
      ? `: ${(Array.isArray(body.errorMessages) ? body.errorMessages.join(' ') : body.message)}`.slice(0, 200)
      : '';
    return { ok: false, error: `Jira API returned HTTP ${response.status}${detail}` };
  }
  return { ok: true, status: response.status, body };
};

// Reads the issue key from the explicit payload first, then the function
// context (issue panel invocations carry extension.issue.key).
const resolveIssueKey = (req) => {
  const direct = req.payload && typeof req.payload.issueKey === 'string'
    ? req.payload.issueKey.trim()
    : '';
  if (direct) {
    return direct;
  }
  const fromContext = req.context && req.context.extension && req.context.extension.issue
    ? req.context.extension.issue.key
    : null;
  return typeof fromContext === 'string' && fromContext.trim() ? fromContext.trim() : null;
};

resolver.define('applyTriageToJira', async (req) => {
  const issueKey = resolveIssueKey(req);
  if (!issueKey) {
    return { ok: false, error: 'No Jira issue found. Open the panel on an issue, then try again.' };
  }
  const summary = req.payload && typeof req.payload.summary === 'object' && req.payload.summary !== null
    ? req.payload.summary
    : {};

  // Comment first: the audit trail is the primary record.
  const comment = await callJira(route`/rest/api/3/issue/${issueKey}/comment`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({ body: buildAuditComment(summary) }),
  });
  if (!comment.ok) {
    return { ok: false, error: comment.error };
  }

  // Labels second: read first so existing labels survive (merge, never wipe).
  // This GET also proves the app can see the issue before writing fields.
  const fetched = await callJira(route`/rest/api/3/issue/${issueKey}?fields=labels`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!fetched.ok) {
    return {
      ok: true,
      warning: `Comment posted, but labels could not be read (${fetched.error}).`,
      commentId: comment.body && comment.body.id ? comment.body.id : null,
      labels: [],
    };
  }
  const existing = fetched.body && fetched.body.fields && Array.isArray(fetched.body.fields.labels)
    ? fetched.body.fields.labels.filter((label) => typeof label === 'string')
    : [];
  const unverified = Array.isArray(summary.unverified) ? summary.unverified.length : 0;
  const highConflicts = Array.isArray(summary.highConflicts) ? summary.highConflicts.length : 0;
  const wanted = [];
  if (unverified > 0) {
    wanted.push(LABEL_NEEDS_REVIEW);
  }
  if (highConflicts > 0) {
    wanted.push(LABEL_INTERACTION_HIGH);
  }
  const merged = [...existing];
  wanted.forEach((label) => {
    if (!merged.includes(label)) {
      merged.push(label);
    }
  });
  const added = wanted.filter((label) => !existing.includes(label));
  if (added.length > 0) {
    const updated = await callJira(route`/rest/api/3/issue/${issueKey}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ fields: { labels: merged } }),
    });
    if (!updated.ok) {
      return {
        ok: true,
        warning: `Comment posted, but labels could not be updated (${updated.error}).`,
        commentId: comment.body && comment.body.id ? comment.body.id : null,
        labels: existing,
      };
    }
  }
  return {
    ok: true,
    commentId: comment.body && comment.body.id ? comment.body.id : null,
    labels: merged,
    addedLabels: added,
  };
});

// ---------------------------------------------------------------------------
// Additive read-only helpers (suggestMedicines, normalizeGenerics)
//
// These two resolvers back the panel's type-ahead and patient-summary card.
// They only call GET /api/algo/autocomplete and POST /api/algo/normalize on
// the same Nirvor_v_4 host, need no new egress or scopes, and never modify
// the triagePrescription response shape or the applyTriageToJira write path.
// ---------------------------------------------------------------------------

// Best-effort GET to an /api/algo/* endpoint. Mirrors fetchAlgo above:
// any failure resolves to null so the panel shows a safe fallback instead.
const fetchAlgoGet = async (baseUrl, path) => {
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timeoutId = controller ? setTimeout(() => controller.abort(), 8000) : null;
  try {
    const response = await fetch(`${baseUrl}${path}`, {
      method: 'GET',
      headers: { Accept: 'application/json' },
      ...(controller ? { signal: controller.signal } : {}),
    });
    if (!response.ok) {
      return null;
    }
    const parsed = await response.json().catch(() => null);
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  } finally {
    if (timeoutId) {
      clearTimeout(timeoutId);
    }
  }
};

// Reads the triage host per invoke, with the same trimming rule as
// triagePrescription, so a `forge variables set` takes effect without a
// code change.
const readBaseUrl = () => (process.env.NIRVOR_TRIAGE_API_URL || '').trim().replace(/\/+$/, '');

// Type-ahead: GET /api/algo/autocomplete?prefix=...&limit=8. Always resolves
// with a { ok, prefix, results, count } shape; failures return ok: false with
// an empty list so the input stays usable.
resolver.define('suggestMedicines', async (req) => {
  const { prefix, limit } = req.payload || {};
  const cleanPrefix = typeof prefix === 'string' ? prefix.trim() : '';
  if (!cleanPrefix) {
    return { ok: false, error: 'Provide a prefix to suggest.', prefix: '', results: [], count: 0 };
  }
  const baseUrl = readBaseUrl();
  if (!baseUrl) {
    return { ok: false, error: 'NIRVOR_TRIAGE_API_URL is not set.', prefix: cleanPrefix, results: [], count: 0 };
  }
  let cleanLimit = 8;
  if (limit !== undefined && limit !== null) {
    const parsed = Number.parseInt(limit, 10);
    if (Number.isFinite(parsed)) {
      cleanLimit = Math.min(20, Math.max(1, parsed));
    }
  }
  const path = `/api/algo/autocomplete?prefix=${encodeURIComponent(cleanPrefix)}&limit=${cleanLimit}`;
  const body = await fetchAlgoGet(baseUrl, path);
  if (!body) {
    return { ok: false, error: 'Autocomplete service did not answer.', prefix: cleanPrefix, results: [], count: 0 };
  }
  const results = Array.isArray(body.results)
    ? body.results.filter((name) => typeof name === 'string')
    : [];
  return {
    ok: body.ok !== false,
    prefix: typeof body.prefix === 'string' ? body.prefix : cleanPrefix,
    results,
    count: results.length,
  };
});

// Ingredient breakdown: POST /api/algo/normalize { generics: [...] }.
// Returns the backend body as-is on success, or ok: false with an empty
// list so the patient card falls back to triage data alone.
resolver.define('normalizeGenerics', async (req) => {
  const { generics } = req.payload || {};
  const cleanGenerics = [...new Set(
    (Array.isArray(generics) ? generics : [])
      .filter((name) => typeof name === 'string')
      .map((name) => name.trim())
      .filter((name) => name && name.toLowerCase() !== 'unknown'),
  )].slice(0, 200);
  if (cleanGenerics.length === 0) {
    return { ok: false, error: 'Provide generic names to normalize.', results: [], count: 0 };
  }
  const baseUrl = readBaseUrl();
  if (!baseUrl) {
    return { ok: false, error: 'NIRVOR_TRIAGE_API_URL is not set.', results: [], count: 0 };
  }
  const body = await fetchAlgo(baseUrl, '/api/algo/normalize', { generics: cleanGenerics });
  if (!body || typeof body !== 'object') {
    return { ok: false, error: 'Normalize service did not answer.', results: [], count: 0 };
  }
  const results = Array.isArray(body.results) ? body.results : [];
  return {
    ok: body.ok !== false,
    results,
    count: typeof body.count === 'number' ? body.count : results.length,
  };
});

// ---------------------------------------------------------------------------
// Rx prescription draft (Forge Key-Value Storage, per issue)
//
// The NCT panel keeps an editable prescription pad. Refreshing NCT-1 must
// keep the draft, so the frontend saves it here keyed by issue key.
// Uses the same storage:app scope the outbreak history already needs, so no
// manifest change is required. Never throws: storage failures resolve to
// ok: false so the panel stays usable.
// ---------------------------------------------------------------------------
const rxDraftKey = (issueKey) => `nirvor-rx-draft-v1:${issueKey}`;

const cleanDraftString = (value, max) => {
  if (typeof value !== 'string') {
    return '';
  }
  return value.trim().slice(0, max);
};

const cleanRxDraft = (draft) => {
  const source = draft && typeof draft === 'object' ? draft : {};
  const rows = Array.isArray(source.rows) ? source.rows : [];
  return {
    patientName: cleanDraftString(source.patientName, 120),
    age: cleanDraftString(source.age, 20),
    ward: cleanDraftString(source.ward, 120),
    doctor: cleanDraftString(source.doctor, 120),
    complaint: cleanDraftString(source.complaint, 240),
    doctorAdvice: cleanDraftString(source.doctorAdvice, 500),
    icd10: cleanDraftString(source.icd10, 240),
    rows: rows.slice(0, 20).map((row) => ({
      medicine: cleanDraftString(row && row.medicine, 200),
      dosage: cleanDraftString(row && row.dosage, 80),
      frequency: cleanDraftString(row && row.frequency, 40),
      duration: cleanDraftString(row && row.duration, 40),
    })),
  };
};

resolver.define('getRxDraft', async (req) => {
  const issueKey = resolveIssueKey(req);
  if (!issueKey) {
    return { ok: false, error: 'No Jira issue found.', issueKey: null, draft: null };
  }
  try {
    const draft = await kvs.get(rxDraftKey(issueKey));
    return { ok: true, issueKey, draft: draft && typeof draft === 'object' ? draft : null };
  } catch (err) {
    const message = err && err.message ? err.message : String(err);
    return { ok: false, error: `Could not read the prescription draft (${message}).`, issueKey, draft: null };
  }
});

const linkedIssueDetails = (issueLinks) => (Array.isArray(issueLinks) ? issueLinks : []).flatMap((link) => {
  const issue = link && (link.inwardIssue || link.outwardIssue);
  if (!issue || typeof issue.key !== 'string') return [];
  return [{ key: issue.key, summary: issue.fields && issue.fields.summary ? issue.fields.summary : '', status: issue.fields && issue.fields.status && issue.fields.status.name ? issue.fields.status.name : 'Unknown' }];
});

const deriveRole = (issueKey, summary, labels) => {
  const text = String(summary || '');
  const lowerLabels = (Array.isArray(labels) ? labels : []).map((label) => String(label).toLowerCase());
  if (/^Pharmacy Review:/i.test(text) || (issueKey !== 'NCT-1' && (lowerLabels.includes('needs-pharmacist-review') || lowerLabels.includes('interaction-high')))) return 'pharmacy';
  if (/^Referral:/i.test(text) || lowerLabels.includes('referral')) return 'referral';
  if (/^Diagnostics \/ Lab:/i.test(text) || lowerLabels.includes('diagnostics') || lowerLabels.includes('lab-order')) return 'diagnostics';
  if (/^Outbreak Alert:/i.test(text) || lowerLabels.includes('outbreak') || lowerLabels.includes('outbreak-watch')) return 'outbreak';
  if (issueKey === 'NCT-4') return 'diagnostics';
  if (issueKey === 'NCT-5') return 'outbreak';
  return 'hub';
};

const adfText = (node) => {
  if (!node || typeof node !== 'object') return '';
  const own = typeof node.text === 'string' ? node.text : '';
  const children = Array.isArray(node.content) ? node.content.map(adfText).join(' ') : '';
  return `${own}${own && children ? ' ' : ''}${children}`.trim();
};

// Supplies role-aware views with only the issue fields they need. It is read
// only and reuses the existing read:jira-work permission.
resolver.define('getIssueContext', async (req) => {
  const issueKey = resolveIssueKey(req);
  if (!issueKey) return { ok: false, error: 'No Jira issue found.' };
  const fetched = await callJira(route`/rest/api/3/issue/${issueKey}?fields=summary,labels,issuelinks,description`, { method: 'GET', headers: { Accept: 'application/json' } });
  if (!fetched.ok) return { ok: false, error: fetched.error };
  const fields = fetched.body && fetched.body.fields ? fetched.body.fields : {};
  const summary = typeof fields.summary === 'string' ? fields.summary : '';
  const labels = Array.isArray(fields.labels) ? fields.labels.filter((label) => typeof label === 'string') : [];
  const serverInfo = await callJira(route`/rest/api/3/serverInfo`, { method: 'GET', headers: { Accept: 'application/json' } });
  const baseUrl = serverInfo.ok && serverInfo.body && typeof serverInfo.body.baseUrl === 'string' ? serverInfo.body.baseUrl.replace(/\/+$/, '') : '';
  const links = linkedIssueDetails(fields.issuelinks).map((link) => ({ ...link, url: baseUrl ? `${baseUrl}/browse/${link.key}` : null }));
  return { ok: true, issueKey, summary, description: adfText(fields.description).slice(0, 2000), labels, links, role: deriveRole(issueKey, summary, labels) };
});

resolver.define('saveRxDraft', async (req) => {
  const issueKey = resolveIssueKey(req);
  if (!issueKey) {
    return { ok: false, error: 'No Jira issue found.' };
  }
  const raw = req.payload && typeof req.payload.draft === 'object' && req.payload.draft !== null
    ? req.payload.draft
    : req.payload || {};
  try {
    await kvs.set(rxDraftKey(issueKey), cleanRxDraft(raw));
    return { ok: true, issueKey };
  } catch (err) {
    const message = err && err.message ? err.message : String(err);
    return { ok: false, error: `Could not save the prescription draft (${message}).` };
  }
});

// ---------------------------------------------------------------------------
// Interconnected NCT tickets (createLinkedTickets)
//
// Creates follow-up issues in the same project and links each back to the
// current NCT issue with a "Relates" link. Reuses the existing read:jira-work
// and write:jira-work scopes: issue GET/POST and issueLink POST are covered,
// so no manifest scope update is needed.
//
// Payload from the panel (all fields optional except the derived triggers):
// {
//   pharmacy: { needed: boolean, reason?: string },
//   referrals: [{ specialty?: string, code?: string }],
//   outbreaks: [{ icd10?: string, ward?: string, detail?: string }],
//   patientName?: string, ward?: string, summaryText?: string
// }
// Always resolves (never throws) so the panel shows a message, not a crash.
// ---------------------------------------------------------------------------
const linkedAdf = (lines) => ({
  version: 1,
  type: 'doc',
  content: (Array.isArray(lines) && lines.length > 0 ? lines : ['Nirvor follow-up ticket.'])
    .slice(0, 20)
    .map(adfParagraph),
});

const createOneIssue = async (projectKey, issueTypeId, summary, descriptionLines, labels) => {
  const created = await callJira(route`/rest/api/3/issue`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({
      fields: {
        project: { key: projectKey },
        summary: String(summary).slice(0, 255),
        description: linkedAdf(descriptionLines),
        issuetype: { id: issueTypeId },
        labels: (Array.isArray(labels) ? labels : [])
          .filter((label) => typeof label === 'string')
          .map((label) => label.trim().replace(/\s+/g, '-').toLowerCase())
          .filter(Boolean)
          .slice(0, 10),
      },
    }),
  });
  if (!created.ok) {
    return { ok: false, error: created.error };
  }
  const key = created.body && created.body.key ? created.body.key : null;
  const id = created.body && created.body.id ? created.body.id : null;
  if (!key) {
    return { ok: false, error: 'Jira created an issue without a key.' };
  }
  return { ok: true, key, id };
};

const linkIssues = async (newKey, currentKey) => {
  const linked = await callJira(route`/rest/api/3/issueLink`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({
      type: { name: 'Relates' },
      inwardIssue: { key: newKey },
      outwardIssue: { key: currentKey },
    }),
  });
  return linked.ok ? { ok: true } : { ok: false, error: linked.error };
};

resolver.define('createLinkedTickets', async (req) => {
  const issueKey = resolveIssueKey(req);
  if (!issueKey) {
    return { ok: false, error: 'No Jira issue found. Open the panel on an issue, then try again.', tickets: [] };
  }
  const payload = req.payload && typeof req.payload === 'object' ? req.payload : {};
  const patientName = cleanDraftString(payload.patientName, 120) || issueKey;
  const ward = cleanDraftString(payload.ward || payload.wardName, 120) || 'default';
  const pharmacy = payload.pharmacy && typeof payload.pharmacy === 'object' ? payload.pharmacy : {};
  const referrals = (Array.isArray(payload.referrals) ? payload.referrals : []).slice(0, 5);
  const outbreaks = (Array.isArray(payload.outbreaks) ? payload.outbreaks : []).slice(0, 5);
  const summaryText = cleanDraftString(payload.summaryText, 500);
  const matchedGenerics = (Array.isArray(payload.matchedGenerics) ? payload.matchedGenerics : []).map((name) => cleanDraftString(name, 120)).filter(Boolean).slice(0, 10);
  const flaggedConflicts = (Array.isArray(payload.flaggedConflicts) ? payload.flaggedConflicts : []).map((name) => cleanDraftString(name, 160)).filter(Boolean).slice(0, 10);
  const icd10Codes = cleanIcd10Codes(payload.icd10Codes);
  const doctorAdvice = cleanDraftString(payload.doctorAdvice, 500);

  // Read the current issue for its project key and a valid issue type id, so
  // the follow-ups are created in the same NCT project with a type Jira
  // accepts. Falls back to the NCT prefix when the GET shape is unexpected.
  const current = await callJira(route`/rest/api/3/issue/${issueKey}?fields=project,issuetype,issuelinks`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (!current.ok) {
    return { ok: false, error: `Could not read ${issueKey} (${current.error}).`, tickets: [] };
  }
  const projectKey = current.body && current.body.fields && current.body.fields.project
    ? current.body.fields.project.key
    : String(issueKey).split('-')[0];
  const issueTypeId = current.body && current.body.fields && current.body.fields.issuetype
    ? current.body.fields.issuetype.id
    : null;
  if (!projectKey || !issueTypeId) {
    return { ok: false, error: `Could not determine the project or issue type for ${issueKey}.`, tickets: [] };
  }
  const existingPrefixes = linkedIssueDetails(current.body && current.body.fields && current.body.fields.issuelinks)
    .map((item) => item.summary);
  const alreadyLinked = (prefix) => existingPrefixes.some((summary) => String(summary).startsWith(prefix));
  const contextLines = [
    `Patient: ${patientName}.`, `Ward: ${ward}.`,
    matchedGenerics.length ? `Matched generics: ${matchedGenerics.join(', ')}.` : null,
    flaggedConflicts.length ? `Flagged conflicts: ${flaggedConflicts.join('; ')}.` : null,
    icd10Codes.length ? `ICD-10: ${icd10Codes.join(', ')}.` : null,
    doctorAdvice ? `Doctor advice: ${doctorAdvice}.` : null,
  ].filter(Boolean);

  // Base URL for clickable /browse/ links. Falls back to keys alone.
  let siteBase = '';
  const serverInfo = await callJira(route`/rest/api/3/serverInfo`, {
    method: 'GET',
    headers: { Accept: 'application/json' },
  });
  if (serverInfo.ok && serverInfo.body && typeof serverInfo.body.baseUrl === 'string') {
    siteBase = serverInfo.body.baseUrl.replace(/\/+$/, '');
  }

  const toCreate = [];
  if (pharmacy.needed === true && !alreadyLinked('Pharmacy Review:')) {
    toCreate.push({
      kind: 'pharmacy',
      summary: `Pharmacy Review: ${patientName}`,
      description: [
        `Follow-up to ${issueKey}: pharmacist review requested from the NCT prescription pad.`,
        `Reason: ${cleanDraftString(pharmacy.reason, 240) || 'high-severity interaction or needs-review line'}.`,
        summaryText ? `Triage: ${summaryText}` : null, ...contextLines,
      ].filter(Boolean),
      labels: [LABEL_INTERACTION_HIGH, LABEL_NEEDS_REVIEW],
    });
  }
  referrals.forEach((referral) => {
    const specialty = cleanDraftString(referral && referral.specialty, 120);
    const code = cleanDraftString(referral && referral.code, 40);
    if ((!specialty && !code) || alreadyLinked('Referral:')) {
      return;
    }
    toCreate.push({
      kind: 'referral',
      summary: `Referral: ${specialty || 'Specialist'} — ${patientName}`,
      description: [
        `Follow-up to ${issueKey}: specialist referral from the NCT prescription pad.`,
        `Department: ${specialty || 'Not mapped'}${code ? ` (ICD-10 ${code})` : ''}.`,
        `Ward: ${ward}.`, ...contextLines,
      ],
      labels: ['referral'],
    });
  });
  outbreaks.forEach((spike) => {
    const code = cleanDraftString(spike && spike.icd10, 40);
    const spikeWard = cleanDraftString(spike && (spike.ward || ward), 120) || ward;
    if (!code || alreadyLinked('Outbreak Alert:')) {
      return;
    }
    toCreate.push({
      kind: 'outbreak',
      summary: `Outbreak Alert: ${code} (${spikeWard})`,
      description: [
        `Follow-up to ${issueKey}: outbreak signal from the NCT prescription pad.`,
        `ICD-10 ${code} in ${spikeWard}${spike && spike.detail ? `: ${cleanDraftString(spike.detail, 200)}` : '.'}`, ...contextLines,
      ],
      labels: ['outbreak-watch'],
    });
  });
  if ((icd10Codes.length > 0 || flaggedConflicts.length > 0) && !alreadyLinked('Diagnostics / Lab:')) {
    toCreate.push({
      kind: 'diagnostics', summary: `Diagnostics / Lab: ${patientName}`,
      description: [`Follow-up to ${issueKey}: diagnostic/lab review requested.`, ...contextLines],
      labels: ['diagnostics', 'lab-order'],
    });
  }

  if (toCreate.length === 0) {
    return { ok: true, issueKey, projectKey, tickets: [], message: 'No linked tickets needed for this result.' };
  }

  const tickets = [];
  const errors = [];
  for (const item of toCreate.slice(0, 7)) {
    const made = await createOneIssue(projectKey, issueTypeId, item.summary, item.description, item.labels);
    if (!made.ok) {
      errors.push(`${item.kind}: ${made.error}`);
      continue;
    }
    const link = await linkIssues(made.key, issueKey);
    tickets.push({
      key: made.key,
      id: made.id,
      kind: item.kind,
      summary: item.summary,
      url: siteBase ? `${siteBase}/browse/${made.key}` : null,
      linkWarning: link.ok ? null : link.error,
    });
    if (!link.ok) {
      errors.push(`${made.key}: link failed (${link.error}).`);
    }
  }

  if (tickets.length === 0) {
    return { ok: false, error: `Could not create linked tickets: ${errors.join(' ')}`.slice(0, 500), tickets: [] };
  }
  return {
    ok: true,
    issueKey,
    projectKey,
    tickets,
    errors,
    message: errors.length > 0 ? `Created ${tickets.length} ticket(s) with warnings.` : null,
  };
});

export const handler = resolver.getDefinitions();
