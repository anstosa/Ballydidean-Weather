import { mkdir } from "node:fs/promises";
import { registerHooks } from "node:module";
import { join } from "node:path";

import { FORECAST_OBSERVATION_STATIONS } from "@weather/domain";

const evidenceUrl = new URL("../dist/evidence.js", import.meta.url).href;

registerHooks({
  // expose the original scoring owner only inside this differential
  load(url, context, nextLoad) {
    const loaded = nextLoad(url, context);

    // leave the production module graph unchanged outside that one owner
    return url === evidenceUrl
      ? {
          ...loaded,
          source: `${Buffer.from(loaded.source).toString("utf8")}\nexport { evaluateRetainedHoldout };\n`,
        }
      : loaded;
  },
});

const { evaluateRetainedHoldout } = await import(evidenceUrl);
const { createHoldoutFixture } = await import("./evidence-fixtures.mjs");
const { canonicalJsonBytes } = await import("../dist/index.js");
const { candidate, marker, preregistration } = await createHoldoutFixture(
  join(process.argv[2], "ledger"),
);

// vary station and forecast losses without adding unavailable metric support
function metrics(temperatureC) {
  return {
    relativeHumidityPercent: null,
    temperatureC,
    windDirectionDegrees: null,
    windGustMps: null,
    windSpeedMps: null,
  };
}

const rows = [];
const base = Date.parse(preregistration.holdoutStartInclusive);
const hour = 3600000;

// leave explicit empty date slots and span more than one scoreable daypart
for (let day = 0; day < 30; day += 1) {
  // preserve some missing consecutive days under moving-block resampling
  if (day === 5 || day === 6 || day === 15) {
    continue;
  }
  for (const offset of [0, 1, 2, 3, 4, 5, 12, 13, 14, 15]) {
    const instant = base + (day * 24 + offset) * hour;
    const validAt = new Date(instant).toISOString();

    // include uneven station availability while retaining each provider family
    for (const [index, station] of FORECAST_OBSERVATION_STATIONS.entries()) {
      // skip only part of a station's cohort so it can still form a scoreable slice
      if (index % 2 === 1 && day % 3 === 0 && offset === 1) {
        continue;
      }
      rows.push({
        metrics: metrics(10 + ((index + day + offset) % 5) / 4),
        physicalStationKey: station.key,
        recordKind: "station_hour",
        validAt,
      });
    }

    rows.push({
      contentHashes: [(day * 24 + offset).toString(16).padStart(64, "0")],
      metrics: metrics(7 + ((day + offset) % 7) / 2),
      recordKind: "legacy_v4_retrieval_snapshot",
      referenceAt: new Date(instant - 23.5 * hour).toISOString(),
      referenceKind: "retrieval_snapshot",
      targetLeadHours: 24,
      validAt,
    });
  }
}

const { evaluationReport, qualificationReceipt } = await evaluateRetainedHoldout({
  candidate,
  holdoutAccessMarker: marker,
  holdoutRows: rows,
  preregistration,
});

const nativeLedgerRoot = join(process.argv[2], "native-ledger");
await mkdir(nativeLedgerRoot, { mode: 0o700 });

process.stdout.write(canonicalJsonBytes({
  candidate,
  evaluation: canonicalJsonBytes(evaluationReport),
  pair: canonicalJsonBytes(evaluationReport.metricBandEvaluations[0]),
  gates: qualificationReceipt.gates,
  marker,
  markerBytes: canonicalJsonBytes(marker),
  nativeLedgerRoot,
  nodeLedgerRoot: join(process.argv[2], "ledger"),
  preregistration,
  rows,
}));
