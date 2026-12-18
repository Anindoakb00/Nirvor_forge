import Resolver from '@forge/resolver';
import { fetch } from '@forge/api';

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

// Calls POST /api/forge/triage on Nirvor_v_4. Always resolves with a structured
// result ({ ok, entities, ... } or { ok: false, error, ... }) so the issue panel
// can show an error instead of sitting on "Loading..." forever.
resolver.define('triagePrescription', async (req) => {
  const { text, lines, top_k: topK } = req.payload || {};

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

    // DSA insights (v-0.0.2): interactions among matched generics, current
    // outbreak signals, and the prioritised review queue. Every call is
    // best-effort via fetchAlgo, so an algo outage never breaks triage.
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
      ok: Boolean(body.ok),
      error: body.ok ? undefined : (body.error || 'Triage API reported an error.'),
      matcher_ready: body.matcher_ready,
      load_error: body.load_error,
      count: body.count ?? entities.length,
      entities,
      algo: {
        available: Boolean(interactions),
        interactions: interactions || { conflicts: [], count: 0, checked: 0, unknown: [] },
        signals: outbreak && Array.isArray(outbreak.signals) ? outbreak.signals : [],
        queue: route && Array.isArray(route.queue) ? route.queue : [],
      },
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
