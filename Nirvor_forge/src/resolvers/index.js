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
    return {
      ok: Boolean(body.ok),
      error: body.ok ? undefined : (body.error || 'Triage API reported an error.'),
      matcher_ready: body.matcher_ready,
      load_error: body.load_error,
      count: body.count ?? entities.length,
      entities,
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
