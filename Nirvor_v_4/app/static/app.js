"use strict";
/* Nirvor Clinical Triage dashboard — same-origin calls to the existing API:
   POST /api/forge/triage, GET /api/forge/health, GET /healthz. No build step. */

const SAMPLE = "Tab. Seclo 20mg\nNapa Extra 500mg\nMonas l0mg\nzzqqxx";

const $ = (id) => document.getElementById(id);
const els = {
  rx: $("rxText"), topK: $("topK"), lineCount: $("lineCount"),
  run: $("runBtn"), runSpinner: $("runSpinner"), runLabel: $("runLabel"),
  sample: $("sampleBtn"), clear: $("clearBtn"), emptySample: $("emptySampleBtn"),
  errorBanner: $("errorBanner"), errorText: $("errorText"),
  degradedBanner: $("degradedBanner"), degradedText: $("degradedText"),
  matcherBadge: $("matcherBadge"), metrics: $("metrics"),
  mTotal: $("mTotal"), mMatched: $("mMatched"), mUnknown: $("mUnknown"), mAvg: $("mAvg"),
  empty: $("emptyState"), skeleton: $("skeleton"), tableWrap: $("tableWrap"),
  tbody: $("resultsBody"), noRows: $("noRows"),
  healthDot: $("healthDot"), healthText: $("healthText"),
  sysLiveness: $("sysLiveness"), sysMatcher: $("sysMatcher"), sysRows: $("sysRows"),
  sysMlRoot: $("sysMlRoot"), sysError: $("sysError"),
};

let lastEntities = [];
let activeFilter = "all";
let loading = false;

function clean(v) {
  if (v === null || v === undefined) return null;
  const s = String(v).trim();
  if (!s || s.toLowerCase() === "undefined" || s.toLowerCase() === "null") return null;
  return s;
}
function isUnknown(v) {
  const s = clean(v);
  return !s || s.toLowerCase() === "unknown";
}
function ratio(conf) {
  const n = typeof conf === "number" && Number.isFinite(conf) ? conf : 0;
  const r = n > 1 ? n / 100 : n;
  return Math.min(1, Math.max(0, r));
}
function pct(conf) { return Math.round(ratio(conf) * 100) + "%"; }
function textCell(text, cls) {
  const el = document.createElement(cls ? "span" : "span");
  if (cls) el.className = cls;
  el.textContent = text;
  return el;
}
function displayName(e) {
  const g = isUnknown(e && e.generic_name) ? null : clean(e.generic_name);
  const b = isUnknown(e && e.brand_name) ? null : clean(e.brand_name);
  if (g && b && g.toLowerCase() !== b.toLowerCase()) return g + " (" + b + ")";
  return g || b || "Unknown";
}
function altName(a) {
  const g = isUnknown(a && a.generic_name) ? null : clean(a.generic_name);
  const b = isUnknown(a && a.brand_name) ? null : clean(a.brand_name);
  if (g && b && g.toLowerCase() !== b.toLowerCase()) return b + " / " + g;
  return g || b || "Unknown";
}
function strengthForm(e) {
  const s = isUnknown(e && e.strength) ? null : clean(e.strength);
  const f = isUnknown(e && e.dosage_form) ? null : clean(e.dosage_form);
  const parts = [s, f].filter(Boolean);
  return parts.length ? parts.join(" · ") : "—";
}
function updateLineCount() {
  const lines = els.rx.value.split(/\r?\n/).filter((l) => l.trim()).length;
  els.lineCount.textContent = lines + (lines === 1 ? " line" : " lines");
  els.run.disabled = loading || !els.rx.value.trim();
}
function setLoading(on) {
  loading = on;
  els.run.disabled = on || !els.rx.value.trim();
  els.sample.disabled = on;
  els.clear.disabled = on;
  els.rx.disabled = on;
  els.runSpinner.hidden = !on;
  els.runLabel.textContent = on ? "Running…" : "Run triage";
  els.skeleton.hidden = !on;
  if (on) { els.empty.hidden = true; els.tableWrap.hidden = true; }
}
function showError(msg) {
  els.errorText.textContent = msg;
  els.errorBanner.hidden = false;
}
function hideBanners() {
  els.errorBanner.hidden = true;
  els.degradedBanner.hidden = true;
}

function confClass(e) {
  if (!e || e.status !== "matched") return "is-low";
  const p = ratio(e.confidence) * 100;
  if (p >= 85) return "is-high";
  if (p >= 60) return "";
  return "is-low";
}

function renderResults() {
  const filtered = lastEntities.filter((e) => {
    if (activeFilter === "matched") return e && e.status === "matched";
    if (activeFilter === "unknown") return !e || e.status !== "matched";
    return true;
  });
  els.tbody.replaceChildren();
  filtered.forEach((e) => {
    const tr = document.createElement("tr");
    if (!e || e.status !== "matched") tr.className = "is-unknown";

    const tdInput = document.createElement("td");
    tdInput.appendChild(textCell(clean(e && e.input) || "—", "ocr"));

    const tdMed = document.createElement("td");
    tdMed.appendChild(textCell(displayName(e), "med-name"));
    const manufacturer = isUnknown(e && e.manufacturer) ? null : clean(e.manufacturer);
    const matchedOn = clean(e && e.matched_on);
    const subParts = [manufacturer, matchedOn ? "via " + matchedOn : null].filter(Boolean);
    if (subParts.length) {
      const sub = document.createElement("div");
      sub.appendChild(textCell(subParts.join(" · "), "med-sub"));
      tdMed.appendChild(sub);
    }
    const alts = e && Array.isArray(e.alternatives) ? e.alternatives : [];
    if (alts.length) {
      const details = document.createElement("details");
      details.className = "alt";
      const summary = document.createElement("summary");
      summary.textContent = "Review " + alts.length + " alternative" + (alts.length === 1 ? "" : "s");
      details.appendChild(summary);
      const ul = document.createElement("ul");
      alts.slice(0, 5).forEach((a) => {
        const li = document.createElement("li");
        const detail = [altName(a), strengthForm(a)].filter((p) => p && p !== "—").join(" ");
        li.textContent = detail + " (" + pct(a && a.confidence) + ")";
        ul.appendChild(li);
      });
      details.appendChild(ul);
      tdMed.appendChild(details);
    }

    const tdStrength = document.createElement("td");
    tdStrength.textContent = strengthForm(e);

    const tdConf = document.createElement("td");
    tdConf.className = "conf-cell";
    const confTop = document.createElement("div");
    confTop.className = "conf-top";
    confTop.appendChild(textCell(pct(e && e.confidence)));
    confTop.appendChild(textCell(e && e.status === "matched" ? "confidence" : "no match", "med-sub"));
    const bar = document.createElement("div");
    bar.className = "conf-bar";
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuemin", "0");
    bar.setAttribute("aria-valuemax", "100");
    bar.setAttribute("aria-valuenow", String(Math.round(ratio(e && e.confidence) * 100)));
    const fill = document.createElement("div");
    fill.className = "conf-fill " + confClass(e);
    fill.style.width = ratio(e && e.confidence) * 100 + "%";
    bar.appendChild(fill);
    tdConf.appendChild(confTop);
    tdConf.appendChild(bar);

    const tdStatus = document.createElement("td");
    const pill = document.createElement("span");
    const matched = e && e.status === "matched";
    pill.className = "pill " + (matched ? "pill-matched" : "pill-review");
    pill.textContent = matched ? "Matched" : "Needs review";
    tdStatus.appendChild(pill);
    const reason = clean(e && e.reason);
    const statusSub = document.createElement("div");
    statusSub.appendChild(textCell(
      matched ? (matchedOn ? "Matched via " + matchedOn : "Matched") : (reason ? "Needs review · " + reason : "Needs review · no confident match"),
      "med-sub"
    ));
    tdStatus.appendChild(statusSub);

    tr.append(tdInput, tdMed, tdStrength, tdConf, tdStatus);
    els.tbody.appendChild(tr);
  });
  els.noRows.hidden = filtered.length !== 0;
  els.tableWrap.hidden = false;
  els.empty.hidden = true;
}

function renderSummary(body) {
  const entities = Array.isArray(body.entities) ? body.entities : [];
  lastEntities = entities;
  const matched = entities.filter((e) => e && e.status === "matched");
  const total = typeof body.count === "number" ? body.count : entities.length;
  els.mTotal.textContent = String(total);
  els.mMatched.textContent = String(matched.length);
  els.mUnknown.textContent = String(entities.length - matched.length);
  els.mAvg.textContent = matched.length
    ? Math.round(matched.reduce((sum, e) => sum + ratio(e.confidence), 0) / matched.length * 100) + "%"
    : "—";
  els.metrics.hidden = false;
  els.matcherBadge.textContent = body.matcher_ready === true ? "Matcher: ready" : "Matcher: degraded";
  els.matcherBadge.className = "badge " + (body.matcher_ready === true ? "badge-good" : "badge-warn");
  if (body.matcher_ready === false) {
    els.degradedText.textContent = "The API answered, but its medicine dataset isn't loaded"
      + (clean(body.load_error) ? " (" + body.load_error + ")" : "")
      + ". Matches may be unconfirmed — check NIRVOR_DATA_DIR on the host.";
    els.degradedBanner.hidden = false;
  }
  renderResults();
}

async function runTriage() {
  hideBanners();
  setLoading(true);
  try {
    const topK = Number.parseInt(els.topK.value, 10) || 3;
    const resp = await fetch("/api/forge/triage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: els.rx.value, top_k: topK }),
    });
    const body = await resp.json().catch(() => null);
    if (!body || typeof body !== "object") {
      showError("The triage service returned an unexpected response.");
      lastEntities = [];
      els.metrics.hidden = true;
      els.empty.hidden = false;
      return;
    }
    if (body.ok !== true) {
      showError(clean(body.error) || "The triage service returned an unexpected response.");
      lastEntities = [];
      els.metrics.hidden = true;
      els.empty.hidden = false;
      return;
    }
    renderSummary(body);
  } catch (err) {
    showError("Triage failed: " + (err && err.message ? err.message : String(err)) + ". Is the Nirvor_v_4 API deployed and reachable?");
    els.empty.hidden = false;
  } finally {
    setLoading(false);
  }
}

function loadSample() {
  els.rx.value = SAMPLE;
  hideBanners();
  updateLineCount();
  els.rx.focus();
}
function clearAll() {
  els.rx.value = "";
  lastEntities = [];
  hideBanners();
  els.metrics.hidden = true;
  els.tableWrap.hidden = true;
  els.empty.hidden = false;
  els.matcherBadge.textContent = "Matcher: idle";
  els.matcherBadge.className = "badge badge-neutral";
  updateLineCount();
}

/* ---------- Health (header pill + system view) ---------- */
async function refreshHealth() {
  els.sysError.hidden = true;
  try {
    const [liveResp, healthResp] = await Promise.all([fetch("/healthz"), fetch("/api/forge/health")]);
    const live = await liveResp.json().catch(() => null);
    const health = await healthResp.json().catch(() => null);
    const liveOk = !!(live && live.ok === true);
    const ready = !!(health && health.ready === true);
    els.sysLiveness.textContent = liveOk ? "Online" : "Unreachable";
    els.sysMatcher.textContent = ready ? "Ready" : "Degraded";
    els.sysRows.textContent = health && typeof health.rows === "number" ? health.rows.toLocaleString() : "—";
    els.sysMlRoot.textContent = "ML root: " + (clean(health && health.ml_root) || "—");
    if (!liveOk) {
      els.healthDot.className = "health-dot is-bad";
      els.healthText.textContent = "Backend unreachable";
    } else if (!ready) {
      els.healthDot.className = "health-dot is-warn";
      els.healthText.textContent = "Backend online · matcher degraded";
    } else {
      els.healthDot.className = "health-dot is-ok";
      els.healthText.textContent = "Backend ready · " + (health.rows || 0).toLocaleString() + " medicines";
    }
    if (health && clean(health.load_error)) {
      els.sysError.textContent = "Matcher load error: " + health.load_error;
      els.sysError.hidden = false;
    }
  } catch (err) {
    els.healthDot.className = "health-dot is-bad";
    els.healthText.textContent = "Backend unreachable";
    els.sysLiveness.textContent = "Unreachable";
    els.sysMatcher.textContent = "—";
    els.sysError.textContent = "Could not reach the backend: " + (err && err.message ? err.message : String(err));
    els.sysError.hidden = false;
  }
}

/* ---------- Tabs & filters ---------- */
document.querySelectorAll(".nav-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".nav-tab").forEach((t) => t.classList.remove("is-active"));
    tab.classList.add("is-active");
    const view = tab.getAttribute("data-view");
    $("view-triage").hidden = view !== "triage";
    $("view-system").hidden = view !== "system";
    if (view === "system") refreshHealth();
  });
});
document.querySelectorAll(".filter").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".filter").forEach((b) => b.classList.remove("is-active"));
    btn.classList.add("is-active");
    activeFilter = btn.getAttribute("data-filter") || "all";
    if (lastEntities.length) renderResults();
  });
});

els.run.addEventListener("click", runTriage);
els.sample.addEventListener("click", loadSample);
els.emptySample.addEventListener("click", loadSample);
els.clear.addEventListener("click", clearAll);
$("refreshHealthBtn").addEventListener("click", refreshHealth);
els.rx.addEventListener("input", updateLineCount);

updateLineCount();
refreshHealth();
setInterval(refreshHealth, 30000);
