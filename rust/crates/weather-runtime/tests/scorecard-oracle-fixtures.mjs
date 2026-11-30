// Side-effect-free genuine scorecard fixtures shared by process differentials.

// build one complete null-safe common metric
export function metric(unit) {
  return {
    adjustedBias: -0.1,
    adjustedMae: 1,
    adjustedP95: 2.5,
    adjustedRmse: 1.25,
    deltaMae: -0.5,
    rawBias: 0.25,
    rawMae: 1.5,
    rawP95: 3,
    rawRmse: 1.75,
    skillInterval95: { lower: 5, upper: 20 },
    skillPercent: 12.5,
    unit,
  };
}

// build one closed aggregate support summary
export function support() {
  return {
    dateCount: 60,
    effectiveWeightSum: 60,
    eventCount: 1_000,
    excludedCount: 2,
    exclusionReasons: { missing_target: 2 },
    fallbackCount: 3,
    fallbackReasons: { source_stale: 3 },
    gapCount: 4,
    rowCount: 1_000,
    targetRowCount: 1_000,
    validHourCount: 240,
    vintageCount: 120,
    wetDateCount: 20,
    wetRowCount: 100,
  };
}

// build one explicit reliability bin
export function reliabilityBin(_value, index) {
  return {
    count: index === 0 ? 0 : 10,
    meanProbability: index === 0 ? null : (index + 0.5) / 10,
    observedFrequency: index === 0 ? null : index / 10,
  };
}

// build ten explicit reliability bins including one empty bin
export function reliability() {
  return Array.from({ length: 10 }, reliabilityBin);
}

// build one genuine same-run rain accumulation diagnostic
export function rainAccumulation(hours) {
  return {
    adjustedMae: 0.5,
    completeWindows: 10,
    hours,
    rawMae: 0.75,
  };
}

// build one genuine threshold diagnostic
export function rainThreshold(thresholdMmPerHour) {
  return {
    adjustedBrier: 0.1,
    csi: 0.5,
    falseAlarms: 2,
    far: 0.2,
    hits: 8,
    misses: 1,
    pod: 8 / 9,
    rawBrier: 0.2,
    reliability: reliability(),
    thresholdMmPerHour,
  };
}

// build one closed set of family identities
export function identities(value) {
  return { rain: value, temperature: value, wind: value };
}

// build one sanitized genuine family card
export function family(name, unit) {
  return {
    bestMatchDiagnostic: name === "wind"
      ? null
      : {
        bestMatchRawMae: 1.4,
        dateCount: 30,
        rowCount: 500,
        sourceAdjustedMae: 1,
        sourceRawMae: 1.5,
        unit,
      },
    comparisonState: "better",
    evidenceClass: "development",
    evidenceCutoffAt: "2026-10-07T00:00:00.000Z",
    family: name,
    metrics: metric(unit),
    qualificationState: "development_only",
    rainDiagnostics: name === "rain"
      ? {
        accumulations: [6, 12, 23].map(rainAccumulation),
        annualBalancedVolumeRatio: 1.1,
        heavyAdjustedMae: 1.1,
        heavyRawMae: 1.4,
        probabilityOrderViolationCount: 0,
        thresholds: [0.1, 1, 2.5].map(rainThreshold),
        wetAdjustedMae: 0.6,
        wetRawMae: 0.8,
        winterBalancedVolumeRatio: 1.2,
      }
      : null,
    recommendation: "retain",
    servingIdentitySha256: name.charCodeAt(0).toString(16).padStart(2, "0").repeat(32),
    servingState: "authorized_active",
    slices: [{
      dimension: "horizon",
      label: "001-024",
      metrics: metric(unit),
      rowCount: 250,
    }],
    support: support(),
    supportState: "sufficient",
  };
}

// build the shared genuine family set
export function families() {
  return {
    rain: family("rain", "millimeters_per_hour"),
    temperature: family("temperature", "celsius"),
    wind: family("wind", "meters_per_second"),
  };
}

// build the shared genuine immutable inputs
export function inputs() {
  return {
    adjustmentEvidenceManifestSha256: "a".repeat(64),
    adjustmentEvidenceWatermarkSha256: "b".repeat(64),
    forecastTrainingManifestSha256: "c".repeat(64),
    localDateFrom: "2026-09-01",
    localDateTo: "2026-09-30",
    reportSha256s: {
      rain: "d".repeat(64),
      temperature: "e".repeat(64),
      wind: "f".repeat(64),
    },
    sourceRevision: "1".repeat(40),
    targetCutoffAt: "2026-10-07T00:00:00.000Z",
  };
}

// capture a comfortably fresh dynamic interval for actual process clocks
export function clockFixture() {
  const now = Date.now();
  return {
    generatedAt: new Date(now - 60_000).toISOString(),
    historyAt: new Date(now - 120_000).toISOString(),
    rainCaptureExpiresAt: new Date(now + 3 * 86_400_000).toISOString(),
    staleGeneratedAt: new Date(now - 120_000).toISOString(),
    staleValidThrough: new Date(now - 60_000).toISOString(),
    validThrough: new Date(now + 6 * 86_400_000).toISOString(),
  };
}

// build one complete legacy aggregate scorecard
export function scorecardV1(clock, overrides = {}) {
  return {
    automaticActivationEligible: false,
    contractVersion: "forecast-adjustment-scorecard/v1",
    families: families(),
    generatedAt: clock.generatedAt,
    inputs: inputs(),
    operatorApprovalRequired: true,
    servingChanged: false,
    siteKey: "ballydidean",
    validThrough: clock.validThrough,
    ...overrides,
  };
}

// build one complete automatic-policy scorecard projection
export function scorecardV2(clock, overrides = {}) {
  return {
    actionLineage: {
      actionSha256: "1".repeat(64),
      attemptSha256: "2".repeat(64),
      predecessorActionSha256: null,
      releaseManifestSha256: "3".repeat(64),
      sourceRevision: "4".repeat(40),
    },
    actionProjectionSha256: "5".repeat(64),
    actionState: "active",
    contractVersion: "forecast-adjustment-scorecard/v2",
    families: families(),
    generatedAt: clock.generatedAt,
    history: [{
      actionLineageSha256: "6".repeat(64),
      actionProjectionSha256: "5".repeat(64),
      actionState: "active",
      attemptSha256: "2".repeat(64),
      occurredAt: clock.historyAt,
      policyDecision: "qualified",
      releaseManifestSha256: "3".repeat(64),
    }],
    identities: {
      active: identities("7".repeat(64)),
      prior: identities(null),
      raw: identities("8".repeat(64)),
      shadow: identities(null),
    },
    inputs: {
      ...inputs(),
      frontierSha256: "9".repeat(64),
      inputManifestSha256: "a".repeat(64),
      reportSha256: "b".repeat(64),
    },
    job: {
      attemptState: "completed",
      backlogState: "clear",
      dueState: "not_due",
      operatorState: "enabled",
      successState: "succeeded",
    },
    policyDecision: "qualified",
    progress: {
      confirmationCompletedEpochs: 4,
      confirmationRequiredEpochs: 4,
      rainCaptureExpiresAt: clock.rainCaptureExpiresAt,
      rollbackCompletedEpochs: 0,
      rollbackRequiredEpochs: 2,
    },
    siteKey: "ballydidean",
    validThrough: clock.validThrough,
    warnings: { capacity: [], capture: [], fallback: [], gauge: [], source: [] },
    ...overrides,
  };
}
