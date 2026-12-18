import Resolver from '@forge/resolver';
import { fetch } from '@forge/api';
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
  const [interactions, outbreak, route] = await Promise.all([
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
    queue: route && Array.isArray(route.queue) ? route.queue : [],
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

export const handler = resolver.getDefinitions();
