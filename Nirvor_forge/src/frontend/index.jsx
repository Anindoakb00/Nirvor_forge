import React, { useEffect, useState } from 'react';
import ForgeReconciler, {
  Badge,
  Box,
  Button,
  ButtonGroup,
  DynamicTable,
  EmptyState,
  Heading,
  Inline,
  Label,
  Lozenge,
  ProgressBar,
  SectionMessage,
  Spinner,
  Stack,
  Strong,
  Tab,
  TabList,
  TabPanel,
  Tabs,
  Tag,
  Text,
  TextArea,
  Textfield,
} from '@forge/react';
import { invoke } from '@forge/bridge';

// Demo preset: Seclo (normal matched), Simvastatin + Clarithromycin (a real
// high-severity pair in the algo_engine interaction graph), zzqqxx (unknown).
const SAMPLE_TEXT = 'Tab. Seclo 20mg\nSimvastatin 20mg\nClarithromycin 500mg\nzzqqxx';

const PLACEHOLDER = 'Tab. Seclo 20mg\nNapa Extra 500mg\nMonas 10mg\n(one medicine per line)';

const cleanValue = (value) => {
  if (value === null || value === undefined) {
    return null;
  }
  const text = String(value).trim();
  if (!text || text.toLowerCase() === 'undefined' || text.toLowerCase() === 'null') {
    return null;
  }
  return text;
};

const isUnknownValue = (value) => {
  const text = cleanValue(value);
  return !text || text.toLowerCase() === 'unknown';
};

const confidenceRatio = (confidence) => {
  const value = typeof confidence === 'number' && Number.isFinite(confidence) ? confidence : 0;
  const ratio = value > 1 ? value / 100 : value;
  return Math.min(1, Math.max(0, ratio));
};

const formatPercent = (confidence) => `${Math.round(confidenceRatio(confidence) * 100)}%`;

const confidenceAppearance = (entity) => {
  if (!entity || entity.status !== 'matched') {
    return 'default';
  }
  const percent = confidenceRatio(entity.confidence) * 100;
  if (percent >= 85) {
    return 'success';
  }
  if (percent >= 60) {
    return 'inprogress';
  }
  return 'removed';
};

const progressAppearance = (entity) => (
  entity && entity.status === 'matched' && confidenceRatio(entity.confidence) >= 0.85
    ? 'success'
    : 'default'
);

const displayName = (entity) => {
  const generic = isUnknownValue(entity && entity.generic_name) ? null : cleanValue(entity.generic_name);
  const brand = isUnknownValue(entity && entity.brand_name) ? null : cleanValue(entity.brand_name);
  if (generic && brand && generic.toLowerCase() !== brand.toLowerCase()) {
    return `${generic} (${brand})`;
  }
  return generic || brand || 'Unknown';
};

const alternativeName = (alternative) => {
  const generic = isUnknownValue(alternative && alternative.generic_name)
    ? null
    : cleanValue(alternative.generic_name);
  const brand = isUnknownValue(alternative && alternative.brand_name)
    ? null
    : cleanValue(alternative.brand_name);
  if (generic && brand && generic.toLowerCase() !== brand.toLowerCase()) {
    return `${brand} / ${generic}`;
  }
  return generic || brand || 'Unknown';
};

const strengthAndForm = (entity) => {
  const strength = isUnknownValue(entity && entity.strength) ? null : cleanValue(entity.strength);
  const form = isUnknownValue(entity && entity.dosage_form) ? null : cleanValue(entity.dosage_form);
  const parts = [strength, form].filter(Boolean);
  return parts.length > 0 ? parts.join(' · ') : '—';
};

const statusText = (entity) => {
  if (entity && entity.status === 'matched') {
    const matchedOn = cleanValue(entity.matched_on);
    return matchedOn ? `Matched · via ${matchedOn}` : 'Matched';
  }
  const reason = cleanValue(entity && entity.reason);
  return reason ? `Needs review · ${reason}` : 'Needs review · no confident match';
};

const alternativesText = (entity) => {
  const alternatives = entity && Array.isArray(entity.alternatives) ? entity.alternatives : [];
  if (alternatives.length === 0) {
    return null;
  }
  const top = alternatives.slice(0, 3).map((alternative) => {
    const detail = [alternativeName(alternative), strengthAndForm(alternative)]
      .filter((part) => part && part !== '—')
      .join(' ');
    return `${detail} (${formatPercent(alternative && alternative.confidence)})`;
  });
  return `Also consider: ${top.join(' · ')}`;
};

const buildRows = (items) => items.map(({ entity, index }) => {
  const altText = alternativesText(entity);
  const manufacturer = isUnknownValue(entity && entity.manufacturer)
    ? null
    : cleanValue(entity.manufacturer);
  return {
    key: `${cleanValue(entity && entity.input) || 'line'}-${index}`,
    cells: [
      {
        key: 'input',
        content: <Text>{cleanValue(entity && entity.input) || '—'}</Text>,
      },
      {
        key: 'match',
        content: (
          <Stack space="space.050">
            <Text>{displayName(entity)}</Text>
            {manufacturer ? <Text>{manufacturer}</Text> : null}
            {altText ? <Text>{altText}</Text> : null}
          </Stack>
        ),
      },
      {
        key: 'strengthForm',
        content: <Text>{strengthAndForm(entity)}</Text>,
      },
      {
        key: 'confidence',
        content: (
          <Stack space="space.050">
            <Inline space="space.050" alignBlock="center">
              <Lozenge appearance={confidenceAppearance(entity)}>
                {formatPercent(entity && entity.confidence)}
              </Lozenge>
            </Inline>
            <ProgressBar
              appearance={progressAppearance(entity)}
              value={confidenceRatio(entity && entity.confidence)}
              ariaLabel={`Confidence ${formatPercent(entity && entity.confidence)} for ${cleanValue(entity && entity.input) || 'line'}`}
            />
          </Stack>
        ),
      },
      {
        key: 'status',
        content: (
          <Stack space="space.050">
            <Inline space="space.050" alignBlock="center">
              <Lozenge appearance={entity && entity.status === 'matched' ? 'success' : 'moved'}>
                {entity && entity.status === 'matched' ? 'matched' : 'needs review'}
              </Lozenge>
            </Inline>
            <Text>{statusText(entity)}</Text>
          </Stack>
        ),
      },
    ],
  };
});

const RESULTS_HEAD = {
  cells: [
    { key: 'input', content: 'OCR input' },
    { key: 'match', content: 'Matched generic / brand' },
    { key: 'strengthForm', content: 'Strength & form' },
    { key: 'confidence', content: 'Confidence' },
    { key: 'status', content: 'Status / reason' },
  ],
};

const ResultsTable = ({ items, emptyText }) => (
  <DynamicTable
    caption="Nirvor triage results"
    head={RESULTS_HEAD}
    rows={buildRows(items)}
    emptyView={<Text>{emptyText}</Text>}
    rowsPerPage={10}
  />
);

const severityAppearance = (severity) => {
  if (severity === 'high') {
    return 'removed';
  }
  if (severity === 'moderate') {
    return 'moved';
  }
  return 'inprogress';
};

// Small helpers for the DSA insights section below.
const asArray = (value) => (Array.isArray(value) ? value : []);
const numberOr = (value, fallback) => (typeof value === 'number' && Number.isFinite(value) ? value : fallback);

// Formats a Poisson p-value: tiny values become "<0.0001" instead of "1e-9".
const formatPValue = (value) => {
  const p = numberOr(value, null);
  if (p === null) {
    return 'n/a';
  }
  return p < 0.0001 ? '<0.0001' : p.toFixed(4);
};

// Shown first: says when findings come from placeholder (fixture_demo) data and
// lists the data gaps the backend reported. Clinicians must see this.
const ProvenanceBanner = ({ provenance, dataGaps }) => {
  const gaps = asArray(dataGaps);
  const hasFixtures = Boolean(provenance && provenance.contains_fixture_data);
  if (!hasFixtures && gaps.length === 0) {
    return null;
  }
  return (
    <SectionMessage
      title={hasFixtures ? 'Demo reference data: not for clinical decisions' : 'Reference data gaps'}
      appearance={hasFixtures ? 'warning' : 'information'}
    >
      <Stack space="space.050">
        {hasFixtures ? (
          <Text>
            {cleanValue(provenance && provenance.notice)
              || 'Some findings come from placeholder data that has not been clinically sourced.'}
          </Text>
        ) : null}
        {gaps.slice(0, 6).map((gap) => <Text key={gap}>{`• ${gap}`}</Text>)}
        {gaps.length > 6 ? <Text>{`…and ${gaps.length - 6} more (see /api/algo/health).`}</Text> : null}
      </Stack>
    </SectionMessage>
  );
};

// One drug-drug conflict: severity, the two ingredients, which prescription
// lines they came from, and the dataset label behind the finding.
const ConflictItem = ({ conflict }) => {
  // Prefer prescription line ids (assess API); fall back to generic names (legacy API).
  const linesA = asArray(conflict && (conflict.lines_a || conflict.inputs_a)).join(', ');
  const linesB = asArray(conflict && (conflict.lines_b || conflict.inputs_b)).join(', ');
  return (
    <Stack space="space.050">
      <Inline space="space.050" alignBlock="center">
        <Lozenge appearance={severityAppearance(conflict && conflict.severity)}>
          {cleanValue(conflict && conflict.severity) || 'unknown'}
        </Lozenge>
        <Strong>{`${cleanValue(conflict && conflict.drug_a) || 'Unknown'} + ${cleanValue(conflict && conflict.drug_b) || 'Unknown'}`}</Strong>
        {conflict && conflict.dataset ? <Tag text={conflict.dataset} /> : null}
      </Inline>
      <Text>{cleanValue(conflict && conflict.explanation) || 'Review this combination before prescribing.'}</Text>
      {linesA || linesB ? (
        <Text>
          {conflict && conflict.same_product
            ? `Both ingredients are in one product: ${linesA}`
            : `Lines: ${linesA || '—'} ↔ ${linesB || '—'}`}
        </Text>
      ) : null}
    </Stack>
  );
};

// One ICD-10 code: its links and a Dijkstra referral route with costs.
const ConditionItem = ({ condition }) => {
  const referral = (condition && condition.referral) || {};
  const links = asArray(condition && condition.links);
  const path = asArray(referral.path);
  return (
    <Stack space="space.050">
      <Inline space="space.050" alignBlock="center">
        <Lozenge appearance="new">{cleanValue(condition && condition.icd10_code) || 'Unknown'}</Lozenge>
        <Text>
          {[cleanValue(referral.condition), cleanValue(referral.specialty)].filter(Boolean).join(' · ')
            || 'No specialty mapping'}
        </Text>
      </Inline>
      {referral.found && path.length > 0 ? (
        <Text>
          {`Referral: ${path.map((node) => node.replace('specialty:', '').replace(/_/g, ' ')).join(' → ')}`
            + ` · cost ${numberOr(referral.total_cost, 0)}`
            + ` · urgency ${cleanValue(referral.urgency_applied) || cleanValue(referral.urgency) || 'routine'}`
            + (referral.urgency_source ? ` (${referral.urgency_source})` : '')}
        </Text>
      ) : (
        <Text>{cleanValue(referral.reason) || 'No referral route found.'}</Text>
      )}
      {links.map((link, index) => (
        <Inline key={`${link && link.target}-${index}`} space="space.050" alignBlock="center">
          <Tag text={cleanValue(link && link.edge_type) || 'link'} />
          <Text>
            {`${cleanValue(link && link.target) || 'Unknown'}${link && link.note ? ` — ${link.note}` : ''}`
              + (link && link.matched_code && link.matched_code !== condition.icd10_code
                ? ` (via ${link.matched_code})` : '')}
          </Text>
          {link && link.dataset ? <Tag text={link.dataset} /> : null}
        </Inline>
      ))}
    </Stack>
  );
};

// Compact strip above the results: the four numbers a reviewer scans first.
// Outbreak wording distinguishes "no history yet" from "tracked, no signals".
const SummaryStrip = ({ matched, needsReview, highConflicts, signals, trackedCases }) => {
  const list = asArray(signals);
  const significant = list.filter((signal) => signal && signal.significant).length;
  const outbreakText = list.length === 0
    ? (numberOr(trackedCases, 0) > 0 ? 'Outbreak: tracked, no signals' : 'Outbreak: no history')
    : `Outbreak: ${list.length} signal${list.length === 1 ? '' : 's'}${significant > 0 ? ` (${significant} significant)` : ''}`;
  return (
    <Inline space="space.100" alignBlock="center">
      <Lozenge appearance="success">{`${matched} matched`}</Lozenge>
      <Lozenge appearance="moved">{`${needsReview} needs review`}</Lozenge>
      <Lozenge appearance={highConflicts > 0 ? 'removed' : 'success'}>
        {`${highConflicts} high conflict${highConflicts === 1 ? '' : 's'}`}
      </Lozenge>
      <Lozenge appearance={significant > 0 ? 'removed' : 'default'}>
        {outbreakText}
      </Lozenge>
    </Inline>
  );
};

// Shown when the algo payload is missing or failed: one banner instead of
// empty tabs. Triage matches above are unaffected.
const AlgoUnavailable = () => (
  <SectionMessage title="Algo insights unavailable" appearance="warning">
    <Text>
      The interaction, outbreak, and routing service did not answer. Medicine
      matches above are unaffected. Check the Nirvor_v_4 deployment if this persists.
    </Text>
  </SectionMessage>
);

// Interactions, duplicates, unverified lines and the recommended review order.
const InteractionsSection = ({ algo }) => {
  const interactions = algo.interactions && typeof algo.interactions === 'object'
    ? algo.interactions
    : {};
  const conflicts = asArray(interactions.conflicts);
  const duplicates = asArray(algo.duplicates);
  const queue = asArray(algo.queue);
  const skipped = asArray(algo.skipped);
  return (
    <Stack space="space.150">
      {algo.mode === 'legacy' ? (
        <Inline space="space.050" alignBlock="center">
          <Lozenge appearance="moved">legacy API</Lozenge>
          <Text>Upgrade Nirvor_v_4 for the full assessment.</Text>
        </Inline>
      ) : null}
      {skipped.length > 0 ? (
        <Inline space="space.050" alignBlock="center">
          <Lozenge appearance="moved">{`${skipped.length} unverified`}</Lozenge>
          <Text>
            {`Not checked for interactions until reviewed: ${skipped.map((item) => cleanValue(item && item.id) || '?').join(', ')}`}
          </Text>
        </Inline>
      ) : null}
      {conflicts.length === 0 ? (
        <Inline space="space.050" alignBlock="center">
          <Lozenge appearance="success">No known drug conflicts</Lozenge>
          <Text>No catalogued interactions among the verified medicines.</Text>
        </Inline>
      ) : (
        <SectionMessage
          title={`Drug interaction warning${conflicts.length === 1 ? '' : 's'} (${conflicts.length})`}
          appearance={conflicts.some((conflict) => conflict && conflict.severity === 'high') ? 'error' : 'warning'}
        >
          <Stack space="space.150">
            {conflicts.map((conflict, index) => (
              <ConflictItem key={`${conflict && conflict.drug_a}-${conflict && conflict.drug_b}-${index}`} conflict={conflict} />
            ))}
          </Stack>
        </SectionMessage>
      )}
      {duplicates.length > 0 ? (
        <SectionMessage title={`Same ingredient on several lines (${duplicates.length})`} appearance="warning">
          <Stack space="space.050">
            {duplicates.map((duplicate, index) => (
              <Text key={`${duplicate && duplicate.ingredient}-${index}`}>
                {`${cleanValue(duplicate && duplicate.ingredient) || 'Unknown'}: ${asArray(duplicate && (duplicate.lines || duplicate.inputs)).join(' · ')}`}
              </Text>
            ))}
          </Stack>
        </SectionMessage>
      ) : null}
      {queue.length > 0 ? (
        <Stack space="space.100">
          <Heading as="h4">Recommended review order</Heading>
          {queue.slice(0, 10).map((item, index) => (
            <Stack key={`${item && item.id}-${index}`} space="space.025">
              <Inline space="space.050" alignBlock="center">
                <Badge appearance="primary">{numberOr(item && item.priority_rank, index + 1)}</Badge>
                <Lozenge appearance={item && item.status === 'matched' ? 'success' : 'moved'}>
                  {item && item.status === 'matched' ? 'matched' : 'needs review'}
                </Lozenge>
                <Text>
                  {`${cleanValue(item && item.id) || `Line ${index + 1}`} · ${isUnknownValue(item && item.generic_name) ? 'Unknown' : cleanValue(item.generic_name)}`}
                </Text>
              </Inline>
              {asArray(item && item.reasons).length > 0 ? (
                <Text>{`Why: ${asArray(item.reasons).join(' · ')}`}</Text>
              ) : null}
            </Stack>
          ))}
        </Stack>
      ) : null}
    </Stack>
  );
};

// ICD-10 codes with their links and Dijkstra referral routes.
const ConditionsSection = ({ algo }) => {
  const conditions = asArray(algo.conditions);
  if (conditions.length === 0) {
    return <Text>No ICD-10 codes in this run — add codes above to see referral routes.</Text>;
  }
  return (
    <Stack space="space.100">
      {conditions.map((condition, index) => (
        <ConditionItem key={`${condition && condition.icd10_code}-${index}`} condition={condition} />
      ))}
    </Stack>
  );
};

// Provenance first (clinicians must see it), then outbreak signals.
const OutbreakSection = ({ algo }) => {
  const signals = asArray(algo.signals);
  return (
    <Stack space="space.150">
      <ProvenanceBanner provenance={algo.provenance} dataGaps={algo.dataGaps} />
      {signals.length === 0 ? (
        <Text>
          {numberOr(algo.trackedCases, 0) > 0
            ? `No signals among ${algo.trackedCases} tracked cases.`
            : 'No case history yet. Add ICD-10 codes to triage runs to start tracking.'}
        </Text>
      ) : signals.map((signal, index) => (
        <Inline key={`${signal && signal.icd10_code}-${index}`} space="space.050" alignBlock="center">
          <Lozenge appearance={signal && signal.significant ? 'removed' : (signal && signal.rising ? 'moved' : 'default')}>
            {cleanValue(signal && signal.icd10_code) || 'Unknown code'}
          </Lozenge>
          <Text>
            {`${numberOr(signal && signal.count, 0)} cases in ${numberOr(signal && signal.window_hours, 24)}h`
              + ` · baseline ${numberOr(signal && signal.baseline_count, 0)}`
              + ` · spike ${numberOr(signal && signal.spike_ratio, 0)}x`
              + ` · p ${formatPValue(signal && signal.p_value)}`}
          </Text>
          {signal && signal.significant ? <Lozenge appearance="removed">significant</Lozenge> : null}
        </Inline>
      ))}
    </Stack>
  );
};

// Patient Summary / Virtual Card: one plain-language card per matched line,
// built from triage entities plus the /api/algo/normalize ingredient
// breakdown and the existing assess review queue / referral routes.
// Purely presentational: a missing normalize payload falls back to triage
// data alone and never hides the matches above.
const normalizeLookup = (results) => {
  const map = {};
  asArray(results).forEach((item) => {
    if (item && typeof item.input === 'string') {
      map[item.input.trim().toLowerCase()] = item;
    }
  });
  return map;
};

const PatientCard = ({ items, normalizeResults, algo }) => {
  const lookup = normalizeLookup(normalizeResults);
  const queue = asArray(algo.queue);
  const conditions = asArray(algo.conditions);
  const matched = items.filter(({ entity }) => entity && entity.status === 'matched');
  if (matched.length === 0) {
    return <Text>No matched medicines in this run — nothing to summarise yet.</Text>;
  }
  return (
    <Stack space="space.150">
      {matched.map(({ entity, index }) => {
        const genericKey = (entity && typeof entity.generic_name === 'string'
          ? entity.generic_name : '').trim().toLowerCase();
        const norm = lookup[genericKey] || {};
        const ingredients = asArray(norm.ingredients).filter((part) => !isUnknownValue(part));
        const routes = asArray(norm.routes).filter((part) => !isUnknownValue(part));
        const queueItem = queue.find((item) => item && item.id === entity.input);
        const reasons = queueItem ? asArray(queueItem.reasons) : [];
        return (
          <Box key={`${cleanValue(entity && entity.input) || 'line'}-${index}`} padding="space.100">
            <Stack space="space.050">
              <Inline space="space.050" alignBlock="center">
                <Strong>{displayName(entity)}</Strong>
                <Lozenge appearance={confidenceAppearance(entity)}>
                  {formatPercent(entity && entity.confidence)}
                </Lozenge>
              </Inline>
              <Text>{strengthAndForm(entity)}</Text>
              {ingredients.length > 0 ? (
                <Text>{`Contains: ${ingredients.join(' + ')}`}</Text>
              ) : null}
              {routes.length > 0 ? (
                <Text>{`How taken: ${routes.join(', ')}`}</Text>
              ) : null}
              {reasons.length > 0 ? (
                <Text>{`Pharmacist note: ${reasons.join(' · ')}`}</Text>
              ) : null}
            </Stack>
          </Box>
        );
      })}
      {conditions.length > 0 ? (
        <Stack space="space.100">
          <Heading as="h4">Department handoff</Heading>
          {conditions.map((condition, index) => (
            <ConditionItem key={`${condition && condition.icd10_code}-${index}`} condition={condition} />
          ))}
        </Stack>
      ) : null}
    </Stack>
  );
};

const App = () => {
  const [prescriptionText, setPrescriptionText] = useState('');
  // Optional comma-separated ICD-10 codes (e.g. "A90, J18.9"). They drive the
  // referral routes and are stored per issue as outbreak history.
  const [icd10Text, setIcd10Text] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [selectedTab, setSelectedTab] = useState(0);
  // Outer section tabs (Matches / Interactions / ICD-10 / Outbreak).
  const [sectionTab, setSectionTab] = useState(0);
  // Jira write-back state: separate spinner and feedback so triage results
  // stay visible while the comment/labels request runs.
  const [jiraLoading, setJiraLoading] = useState(false);
  const [jiraFeedback, setJiraFeedback] = useState(null);
  // Type-ahead suggestions for the line being typed (additive: failures
  // leave an empty list and the input stays usable).
  const [suggestions, setSuggestions] = useState([]);
  const [suggestLoading, setSuggestLoading] = useState(false);
  // Ingredient breakdown for the Patient Summary card (additive: a failed
  // call leaves an empty list and the card falls back to triage data).
  const [normalizeResults, setNormalizeResults] = useState([]);

  // Debounced type-ahead on the last prescription line (minimum 2 chars).
  // Skipped while triage is running so results stay stable.
  useEffect(() => {
    if (isLoading) {
      return undefined;
    }
    const typedLines = prescriptionText.split('\n');
    const current = typedLines[typedLines.length - 1].trim();
    if (current.length < 2) {
      setSuggestions([]);
      return undefined;
    }
    const timer = setTimeout(async () => {
      setSuggestLoading(true);
      try {
        const response = await invoke('suggestMedicines', { prefix: current, limit: 8 });
        setSuggestions(response && response.ok === true && Array.isArray(response.results)
          ? response.results.filter((name) => typeof name === 'string').slice(0, 8)
          : []);
      } catch {
        setSuggestions([]);
      } finally {
        setSuggestLoading(false);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [prescriptionText, isLoading]);

  // Replaces the line being typed with the chosen suggestion.
  const applySuggestion = (name) => {
    const typedLines = prescriptionText.split('\n');
    typedLines[typedLines.length - 1] = name;
    setPrescriptionText(typedLines.join('\n'));
    setSuggestions([]);
  };

  // Every exit path clears the loading state: a failed resolver call must show
  // an error, never leave the panel sitting on a spinner.
  const runTriage = async () => {
    setIsLoading(true);
    setError(null);
    setResult(null);
    setJiraFeedback(null);
    setSuggestions([]);
    setNormalizeResults([]);
    try {
      const response = await invoke('triagePrescription', {
        text: prescriptionText,
        icd10_codes: icd10Text,
      });
      if (!response || response.ok !== true) {
        setError((response && response.error) || 'The triage service returned an unexpected response.');
        return;
      }
      const responseEntities = Array.isArray(response.entities) ? response.entities : [];
      setResult({ ...response, entities: responseEntities });
      setSelectedTab(0);
      setSectionTab(0);
      // Ingredient breakdown for the Patient Summary card. Additive only:
      // a failed call leaves an empty list and the card uses triage data.
      const generics = [...new Set(responseEntities
        .filter((entity) => entity && entity.status === 'matched'
          && typeof entity.generic_name === 'string')
        .map((entity) => entity.generic_name.trim())
        .filter((name) => name && name.toLowerCase() !== 'unknown'))];
      if (generics.length > 0) {
        try {
          const normalized = await invoke('normalizeGenerics', { generics });
          if (normalized && normalized.ok !== false && Array.isArray(normalized.results)) {
            setNormalizeResults(normalized.results);
          }
        } catch {
          // Ignore: the summary card falls back to triage data alone.
        }
      }
    } catch (err) {
      const message = err && err.message ? err.message : String(err);
      setError(`Triage failed: ${message}. Is the Nirvor_v_4 API deployed and reachable?`);
    } finally {
      setIsLoading(false);
    }
  };

  const loadSample = () => {
    setPrescriptionText(SAMPLE_TEXT);
    setError(null);
  };

  const clearAll = () => {
    setPrescriptionText('');
    setIcd10Text('');
    setResult(null);
    setError(null);
    setSuggestions([]);
    setNormalizeResults([]);
    setIsLoading(false);
    setSelectedTab(0);
    setSectionTab(0);
    setJiraLoading(false);
    setJiraFeedback(null);
  };

  const entities = result && Array.isArray(result.entities) ? result.entities : [];
  const indexedEntities = entities.map((entity, index) => ({ entity, index }));
  const matchedItems = indexedEntities.filter(({ entity }) => entity && entity.status === 'matched');
  const unknownItems = indexedEntities.filter(({ entity }) => !entity || entity.status !== 'matched');

  // Derived numbers shared by the summary strip and the Jira audit comment.
  const algo = result && typeof result.algo === 'object' && result.algo !== null ? result.algo : {};
  const algoConflicts = asArray(algo.interactions && algo.interactions.conflicts);
  const highConflicts = algoConflicts.filter((conflict) => conflict && conflict.severity === 'high');
  const algoSignals = asArray(algo.signals);

  // Posts the audit-log comment and merges risk labels on the current issue.
  // The resolver derives the issue key from context; the summary below is the
  // only payload, and it never re-runs triage or touches outbreak history.
  const logToJira = async () => {
    if (!result || isLoading || jiraLoading) {
      return;
    }
    setJiraLoading(true);
    setJiraFeedback(null);
    try {
      const response = await invoke('applyTriageToJira', {
        summary: {
          matched: matchedItems.map(({ entity }) => `${displayName(entity)} (${formatPercent(entity && entity.confidence)})`),
          highConflicts: highConflicts.map((conflict) => (
            `${cleanValue(conflict && conflict.drug_a) || 'Unknown'} + ${cleanValue(conflict && conflict.drug_b) || 'Unknown'}`
          )),
          unverified: unknownItems.map(({ entity }) => cleanValue(entity && entity.input) || 'line'),
          conditions: asArray(algo.conditions).map((condition) => {
            const referral = (condition && condition.referral) || {};
            return `${cleanValue(condition && condition.icd10_code) || 'Unknown'} → ${cleanValue(referral.specialty) || 'no mapping'}`;
          }),
          demoData: Boolean(algo.provenance && algo.provenance.contains_fixture_data),
          provenanceNotice: algo.provenance ? cleanValue(algo.provenance.notice) : null,
        },
      });
      if (!response || response.ok !== true) {
        setJiraFeedback({ type: 'error', text: (response && response.error) || 'The Jira update returned an unexpected response.' });
        return;
      }
      const added = asArray(response.addedLabels);
      const commentRef = response.commentId ? ` (comment ${response.commentId})` : '';
      const labelRef = added.length > 0 ? ` Labels added: ${added.join(', ')}.` : ' No new labels needed.';
      const warningRef = response.warning ? ` Note: ${response.warning}` : '';
      setJiraFeedback({ type: 'success', text: `Logged to Jira${commentRef}.${labelRef}${warningRef}` });
    } catch (err) {
      const message = err && err.message ? err.message : String(err);
      setJiraFeedback({ type: 'error', text: `Jira update failed: ${message}.` });
    } finally {
      setJiraLoading(false);
    }
  };

  const statusLozenge = isLoading ? (
    <Lozenge appearance="inprogress">Running</Lozenge>
  ) : error ? (
    <Lozenge appearance="removed">Unavailable</Lozenge>
  ) : result ? (
    result.matcher_ready === true ? (
      <Lozenge appearance="success">Ready</Lozenge>
    ) : (
      <Lozenge appearance="moved">Degraded</Lozenge>
    )
  ) : (
    <Lozenge appearance="default">Idle</Lozenge>
  );

  return (
    <Stack space="space.250">
      <Stack space="space.050">
        <Inline space="space.100" alignBlock="center" spread="space-between">
          <Heading as="h2">Nirvor Clinical Triage</Heading>
          {statusLozenge}
        </Inline>
        <Text>
          Match OCR prescription lines against the Bangladesh medicine dataset — review
          low-confidence lines before clinical use.
        </Text>
      </Stack>

      {result && result.matcher_ready === false ? (
        <SectionMessage title="Matcher dataset not loaded" appearance="warning">
          <Text>
            The triage API answered, but its medicine dataset isn&apos;t loaded
            {result.load_error ? ` (${result.load_error})` : ''}. Matches below may be
            unconfirmed — check NIRVOR_DATA_DIR and the dataset files on the Nirvor_v_4 host.
          </Text>
        </SectionMessage>
      ) : null}

      <Stack space="space.100">
        <Label labelFor="prescription-text">Prescription text — one medicine per line</Label>
        <TextArea
          id="prescription-text"
          name="prescription-text"
          value={prescriptionText}
          onChange={(event) => setPrescriptionText(event.target.value)}
          placeholder={PLACEHOLDER}
          minimumRows={6}
          isDisabled={isLoading}
        />
        {suggestLoading ? (
          <Text>Searching medicines…</Text>
        ) : null}
        {suggestions.length > 0 ? (
          <Box padding="space.100">
            <Stack space="space.050">
              {suggestions.map((name) => (
                <Button key={name} appearance="subtle" onClick={() => applySuggestion(name)}>
                  {name}
                </Button>
              ))}
            </Stack>
          </Box>
        ) : null}
        <Label labelFor="icd10-codes">ICD-10 codes (optional, comma separated)</Label>
        <Textfield
          id="icd10-codes"
          name="icd10-codes"
          value={icd10Text}
          onChange={(event) => setIcd10Text(event.target.value)}
          placeholder="e.g. A90, J18.9"
          isDisabled={isLoading}
        />
        <Inline space="space.100" alignBlock="center">
          <ButtonGroup>
            <Button
              appearance="primary"
              onClick={runTriage}
              isDisabled={isLoading || jiraLoading || !prescriptionText.trim()}
            >
              Run triage
            </Button>
            <Button onClick={loadSample} isDisabled={isLoading || jiraLoading}>
              Load sample
            </Button>
            <Button
              onClick={logToJira}
              isDisabled={!result || isLoading || jiraLoading}
            >
              Log to Jira
            </Button>
            <Button appearance="subtle" onClick={clearAll} isDisabled={isLoading && !prescriptionText}>
              Clear
            </Button>
          </ButtonGroup>
          {isLoading ? (
            <Inline space="space.050" alignBlock="center">
              <Spinner size="small" label="Matching medicines" />
              <Text>Matching medicines…</Text>
            </Inline>
          ) : null}
          {jiraLoading ? (
            <Inline space="space.050" alignBlock="center">
              <Spinner size="small" label="Logging to Jira" />
              <Text>Logging to Jira…</Text>
            </Inline>
          ) : null}
        </Inline>
      </Stack>

      {error ? (
        <SectionMessage title="Triage unavailable" appearance="error">
          <Text>{error}</Text>
        </SectionMessage>
      ) : null}

      {jiraFeedback ? (
        <SectionMessage
          title={jiraFeedback.type === 'success' ? 'Jira updated' : 'Jira update failed'}
          appearance={jiraFeedback.type === 'success' ? 'confirmation' : 'error'}
        >
          <Text>{jiraFeedback.text}</Text>
        </SectionMessage>
      ) : null}

      {isLoading ? (
        <Inline space="space.100" alignBlock="center">
          <Spinner size="medium" label="Running triage" />
          <Text>Matching medicines against the dataset — this usually takes a few seconds.</Text>
        </Inline>
      ) : null}

      {!result && !isLoading && !error ? (
        <EmptyState
          header="No triage results yet"
          headingLevel={3}
          width="narrow"
          description="Paste OCR prescription text above — one medicine per line — then choose Run triage. Or load the sample to see matched, low-confidence, and unknown lines."
          primaryAction={
            <Button onClick={loadSample}>Load sample</Button>
          }
        />
      ) : null}

      {result ? (
        <Stack space="space.200">
          <SummaryStrip
            matched={matchedItems.length}
            needsReview={unknownItems.length}
            highConflicts={highConflicts.length}
            signals={algoSignals}
            trackedCases={algo.trackedCases}
          />

          <Tabs id="triage-sections" selected={sectionTab} onChange={setSectionTab}>
            <TabList>
              <Tab>Matches</Tab>
              <Tab>Interactions & Duplicates</Tab>
              <Tab>ICD-10 & Routing</Tab>
              <Tab>Outbreak / Provenance</Tab>
              <Tab>Patient Summary</Tab>
            </TabList>
            <TabPanel>
              {entities.length === 0 ? (
                <SectionMessage title="No medicine lines recognised" appearance="warning">
                  <Text>
                    No medicine lines were recognised. Paste one medicine per line and run
                    triage again.
                  </Text>
                </SectionMessage>
              ) : (
                <Tabs id="triage-results" selected={selectedTab} onChange={setSelectedTab}>
                  <TabList>
                    <Tab>{`All (${indexedEntities.length})`}</Tab>
                    <Tab>{`Matched (${matchedItems.length})`}</Tab>
                    <Tab>{`Needs Review (${unknownItems.length})`}</Tab>
                  </TabList>
                  <TabPanel>
                    <ResultsTable
                      items={indexedEntities}
                      emptyText="No results in this view."
                    />
                  </TabPanel>
                  <TabPanel>
                    <ResultsTable
                      items={matchedItems}
                      emptyText="No matched medicines in this run. Check the Needs Review tab."
                    />
                  </TabPanel>
                  <TabPanel>
                    <ResultsTable
                      items={unknownItems}
                      emptyText="Nothing needs review — every line matched confidently."
                    />
                  </TabPanel>
                </Tabs>
              )}
            </TabPanel>
            <TabPanel>
              {algo.available === true ? <InteractionsSection algo={algo} /> : <AlgoUnavailable />}
            </TabPanel>
            <TabPanel>
              {algo.available === true ? <ConditionsSection algo={algo} /> : <AlgoUnavailable />}
            </TabPanel>
            <TabPanel>
              {algo.available === true ? <OutbreakSection algo={algo} /> : <AlgoUnavailable />}
            </TabPanel>
            <TabPanel>
              <PatientCard items={indexedEntities} normalizeResults={normalizeResults} algo={algo} />
            </TabPanel>
          </Tabs>
        </Stack>
      ) : null}
    </Stack>
  );
};

ForgeReconciler.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
