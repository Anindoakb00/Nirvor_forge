import React, { useState } from 'react';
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
  Tab,
  TabList,
  TabPanel,
  Tabs,
  Text,
  TextArea,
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

// DSA insights from /api/algo/* (v-0.0.2), rendered below the NCT-1 match
// results with UI Kit components only. A missing or failed algo payload
// degrades to a warning banner — it never hides the triage results above.
const AlgoInsights = ({ algo }) => {
  if (!algo || typeof algo !== 'object') {
    return null;
  }
  const interactions = algo.interactions && typeof algo.interactions === 'object'
    ? algo.interactions
    : {};
  const conflicts = Array.isArray(interactions.conflicts) ? interactions.conflicts : [];
  const signals = Array.isArray(algo.signals) ? algo.signals : [];
  const activeSpikes = signals.filter((signal) => signal && signal.rising === true);
  const queue = Array.isArray(algo.queue) ? algo.queue : [];

  return (
    <Stack space="space.200">
      <Heading as="h3">DSA insights</Heading>

      {algo.available !== true ? (
        <SectionMessage title="Algo insights unavailable" appearance="warning">
          <Text>
            The interaction, outbreak, and routing service did not answer. Medicine
            matches above are unaffected — check the Nirvor_v_4 deployment if this persists.
          </Text>
        </SectionMessage>
      ) : conflicts.length === 0 ? (
        <Inline space="space.050" alignBlock="center">
          <Lozenge appearance="success">No known drug conflicts</Lozenge>
          <Text>No catalogued interactions among the matched medicines.</Text>
        </Inline>
      ) : (
        <SectionMessage
          title={`Drug interaction warning${conflicts.length === 1 ? '' : 's'} (${conflicts.length})`}
          appearance={conflicts.some((conflict) => conflict && conflict.severity === 'high') ? 'error' : 'warning'}
        >
          <Stack space="space.100">
            {conflicts.map((conflict, index) => (
              <Stack key={`${conflict && conflict.drug_a}-${conflict && conflict.drug_b}-${index}`} space="space.050">
                <Inline space="space.050" alignBlock="center">
                  <Lozenge appearance={severityAppearance(conflict && conflict.severity)}>
                    {cleanValue(conflict && conflict.severity) || 'low'}
                  </Lozenge>
                  <Text>
                    {`${cleanValue(conflict && conflict.drug_a) || 'Unknown'} + ${cleanValue(conflict && conflict.drug_b) || 'Unknown'}`}
                  </Text>
                </Inline>
                <Text>{cleanValue(conflict && conflict.explanation) || 'Review this combination before prescribing.'}</Text>
              </Stack>
            ))}
          </Stack>
        </SectionMessage>
      )}

      <Stack space="space.100">
        <Heading as="h4">Ward outbreak monitor</Heading>
        {algo.available !== true ? (
          <Inline space="space.050" alignBlock="center">
            <Lozenge appearance="default">No data</Lozenge>
            <Text>Ward outbreak monitor: unavailable — the algo service did not answer.</Text>
          </Inline>
        ) : activeSpikes.length === 0 ? (
          <Inline space="space.050" alignBlock="center">
            <Lozenge appearance="success">All clear</Lozenge>
            <Text>Ward outbreak monitor: 0 active spikes in the current window</Text>
          </Inline>
        ) : (
          <Inline space="space.050" alignBlock="center">
            <Lozenge appearance="removed">{`${activeSpikes.length} active spike${activeSpikes.length === 1 ? '' : 's'}`}</Lozenge>
            <Text>{`Ward outbreak monitor: ${activeSpikes.length} active spike${activeSpikes.length === 1 ? '' : 's'} in the current window`}</Text>
          </Inline>
        )}
        {signals.map((signal, index) => (
          <Inline key={`${signal && signal.icd10_code}-${index}`} space="space.050" alignBlock="center">
            <Lozenge appearance={signal && signal.rising ? 'removed' : 'moved'}>
              {cleanValue(signal && signal.icd10_code) || 'Unknown code'}
            </Lozenge>
            <Text>
              {`${signal && typeof signal.count === 'number' ? signal.count : 0} cases in ${signal && typeof signal.window_hours === 'number' ? signal.window_hours : 24}h · spike ${signal && typeof signal.spike_ratio === 'number' ? signal.spike_ratio : 0}x vs baseline`}
            </Text>
          </Inline>
        ))}
      </Stack>

      {queue.length > 0 ? (
        <Stack space="space.100">
          <Heading as="h4">Recommended review order</Heading>
          <Text>Needs-review lines first, then the blurriest OCR — safest order to work the queue.</Text>
          {queue.slice(0, 10).map((item, index) => (
            <Inline key={`${item && item.id}-${index}`} space="space.050" alignBlock="center">
              <Badge appearance="primary">{item && typeof item.priority_rank === 'number' ? item.priority_rank : index + 1}</Badge>
              <Lozenge appearance={item && item.status === 'matched' ? 'success' : 'moved'}>
                {item && item.status === 'matched' ? 'matched' : 'needs review'}
              </Lozenge>
              <Text>
                {`${cleanValue(item && item.id) || `Line ${index + 1}`} · ${isUnknownValue(item && item.generic_name) ? 'Unknown' : cleanValue(item.generic_name)} · confidence ${formatPercent(item && item.confidence)}`}
              </Text>
            </Inline>
          ))}
        </Stack>
      ) : null}
    </Stack>
  );
};

const App = () => {
  const [prescriptionText, setPrescriptionText] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [selectedTab, setSelectedTab] = useState(0);

  // Every exit path clears the loading state: a failed resolver call must show
  // an error, never leave the panel sitting on a spinner.
  const runTriage = async () => {
    setIsLoading(true);
    setError(null);
    setResult(null);
    try {
      const response = await invoke('triagePrescription', { text: prescriptionText });
      if (!response || response.ok !== true) {
        setError((response && response.error) || 'The triage service returned an unexpected response.');
        return;
      }
      setResult({ ...response, entities: Array.isArray(response.entities) ? response.entities : [] });
      setSelectedTab(0);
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
    setResult(null);
    setError(null);
    setIsLoading(false);
    setSelectedTab(0);
  };

  const entities = result && Array.isArray(result.entities) ? result.entities : [];
  const indexedEntities = entities.map((entity, index) => ({ entity, index }));
  const matchedItems = indexedEntities.filter(({ entity }) => entity && entity.status === 'matched');
  const unknownItems = indexedEntities.filter(({ entity }) => !entity || entity.status !== 'matched');
  const totalCount = result ? (result.count ?? entities.length) : 0;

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
        <Inline space="space.100" alignBlock="center">
          <ButtonGroup>
            <Button
              appearance="primary"
              onClick={runTriage}
              isDisabled={isLoading || !prescriptionText.trim()}
            >
              Run triage
            </Button>
            <Button onClick={loadSample} isDisabled={isLoading}>
              Load sample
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
        </Inline>
      </Stack>

      {error ? (
        <SectionMessage title="Triage unavailable" appearance="error">
          <Text>{error}</Text>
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
          <Inline space="space.150" alignBlock="center">
            <Box padding="space.150">
              <Stack space="space.050">
                <Text>Lines processed</Text>
                <Inline space="space.050" alignBlock="center">
                  <Badge appearance="primary">{totalCount}</Badge>
                  <Text>total</Text>
                </Inline>
              </Stack>
            </Box>
            <Box padding="space.150">
              <Stack space="space.050">
                <Text>Matched</Text>
                <Lozenge appearance="success">{`${matchedItems.length} matched`}</Lozenge>
              </Stack>
            </Box>
            <Box padding="space.150">
              <Stack space="space.050">
                <Text>Needs review</Text>
                <Lozenge appearance="moved">{`${unknownItems.length} needs review`}</Lozenge>
              </Stack>
            </Box>
          </Inline>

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

          <AlgoInsights algo={result.algo} />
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
