import { createHash } from "node:crypto";
import { constants } from "node:fs";
import {
  lstat,
  open,
  readdir,
  realpath,
  statfs,
} from "node:fs/promises";
import { isAbsolute, resolve } from "node:path";

import {
  validateBackendPerformancePhysicalSessionBundle,
} from "./backend-performance-direct-physical-session.mjs";
import {
  canonicalReceiptBytes,
  readCanonicalPerformanceBaselineSource,
} from "./backend-performance-receipts.mjs";

export const BACKEND_PERFORMANCE_PHYSICAL_CUSTODY_VERSION =
  "weather-backend-physical-performance-custody/v2";

const PRODUCTION_ROOT =
  "/home/ubuntu/.weather/backend-performance-evidence/physical-v2";
const PRODUCTION_UID = 1000n;
const RUN_SLOT_IDS = Object.freeze([
  "run-slot-01",
  "run-slot-02",
  "run-slot-03",
  "run-slot-04",
  "run-slot-05",
]);
const ROOT_MEMBERS = Object.freeze([
  "artifacts",
  "manifest.json",
  "slots",
  "terminal-rows.json",
]);
const SLOT_MEMBERS = Object.freeze(RUN_SLOT_IDS.map(
  // derive the fixed slot filenames
  (runSlotId) => `${runSlotId}.json`,
));
const SHA256_PATTERN = /^[0-9a-f]{64}$/u;
const MAX_MANIFEST_BYTES = 1024 * 1024;
const MAX_TERMINAL_ROWS_BYTES = 32 * 1024 * 1024;
const MAX_SLOT_BYTES = 16 * 1024 * 1024;
const MAX_ARTIFACT_BYTES = 64 * 1024 * 1024;
const MAX_ARTIFACT_COUNT = 50_000;
const MAX_TOTAL_ARTIFACT_BYTES = 512 * 1024 * 1024;
const SOURCE_IDENTITY_KEYS = Object.freeze([
  "deployedSourceProofSha256",
  "imageIdentitiesSha256",
  "inventorySha256",
  "measurementSourceReceiptSha256",
  "release",
  "releaseEnvironmentSha256",
  "runtimeMapSha256",
  "schemaRelease",
  "sourceRevision",
  "targetHostReceiptSha256",
]);
const SYNTHETIC_SOURCE_KEYS = Object.freeze([
  "authority",
  "canonicalEligible",
  "receiptSha256",
  "sourceIdentity",
]);
const MANIFEST_SOURCE_BINDINGS = Object.freeze([
  "deployedSourceProofSha256",
  "imageIdentitiesSha256",
  "inventorySha256",
  "measurementSourceReceiptSha256",
  "release",
  "releaseEnvironmentSha256",
  "runtimeMapSha256",
  "schemaRelease",
  "sourceRevision",
]);
const MANIFEST_ARTIFACT_KEYS = Object.freeze([
  ["source", "dataSnapshotSha256"],
  ["source", "configSha256"],
  ["measurement", "clientHostReceiptSha256"],
  ["measurement", "clientRuntimeSha256"],
  ["measurement", "topologySha256"],
  ["measurement", "limitsSha256"],
  ["measurement", "cachePolicySha256"],
  ["measurement", "transportPolicySha256"],
  ["measurement", "controllerSha256"],
  ["measurement", "clientSha256"],
  ["measurement", "resourceCollectorSha256"],
]);

// create one classified custody error
function fail(code, message, cause = undefined) {
  const error = new Error(message, cause === undefined ? undefined : { cause });
  error.code = code;
  return error;
}

// require one custody invariant
function requireInvariant(condition, code, message) {
  // reject incomplete custody evidence
  if (!condition) {
    throw fail(code, message);
  }
}

// compare text by code units
function compareText(left, right) {
  // preserve identical text
  if (left === right) {
    return 0;
  }
  return left < right ? -1 : 1;
}

// identify one record-shaped value
function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

// require one exact closed record
function requireExactKeys(value, expectedKeys, label) {
  const actualKeys = isRecord(value)
    ? Object.keys(value).sort(compareText)
    : [];
  const wantedKeys = [...expectedKeys].sort(compareText);
  requireInvariant(
    isRecord(value)
      && Object.getOwnPropertySymbols(value).length === 0
      && JSON.stringify(actualKeys) === JSON.stringify(wantedKeys),
    "physical-custody.schema",
    `${label} must have the exact closed schema`,
  );
}

// compute one exact byte digest
function sha256(bytes) {
  return createHash("sha256").update(bytes).digest("hex");
}

// compare one private file identity
function sameFileIdentity(left, right) {
  return left.dev === right.dev
    && left.ino === right.ino
    && left.size === right.size
    && left.mtimeNs === right.mtimeNs
    && left.ctimeNs === right.ctimeNs
    && left.mode === right.mode
    && left.uid === right.uid
    && left.gid === right.gid
    && left.nlink === right.nlink;
}

// compare one pinned directory identity
function sameDirectoryIdentity(left, right) {
  return left.dev === right.dev
    && left.ino === right.ino
    && left.mode === right.mode
    && left.uid === right.uid
    && left.gid === right.gid
    && left.nlink === right.nlink;
}

// map one pinned directory into procfs
function pinnedPath(directory, name = null) {
  const base = `/proc/self/fd/${String(directory.handle.fd)}`;
  return name === null ? base : `${base}/${name}`;
}

// classify one private path failure
function classifyPathError(error, label) {
  // preserve custody classifications
  if (typeof error?.code === "string" && error.code.includes(".")) {
    return error;
  }
  // identify symlink rejection
  if (error?.code === "ELOOP") {
    return fail("physical-custody.path-symlink", `${label} must not be a symbolic link`, error);
  }
  return fail("physical-custody.path", `${label} is unavailable or unsafe`, error);
}

// pin one exact private directory
async function pinPrivateDirectory(path, expectedUid) {
  let handle;

  try {
    const filesystem = await statfs("/proc/self/fd", { bigint: true });
    requireInvariant(
      filesystem.type === 0x9fa0n,
      "physical-custody.path",
      "procfs descriptor bridge is unavailable",
    );
    handle = await open(
      path,
      constants.O_RDONLY
        | constants.O_DIRECTORY
        | constants.O_NOFOLLOW
        | constants.O_NONBLOCK,
    );
    const identity = await handle.stat({ bigint: true });
    requireInvariant(
      identity.isDirectory()
        && identity.uid === expectedUid
        && (identity.mode & 0o777n) === 0o700n,
      "physical-custody.path",
      `${path} must be an exact owner-private directory`,
    );
    return { handle, identity, path };
  } catch (error) {
    // close one rejected descriptor
    if (handle !== undefined) {
      await handle.close();
    }
    throw classifyPathError(error, path);
  }
}

// pin one exact private child directory
async function pinPrivateChildDirectory(parent, name) {
  return pinPrivateDirectory(pinnedPath(parent, name), parent.identity.uid).then(
    // preserve the stable display path
    (directory) => ({ ...directory, path: resolve(parent.path, name) }),
  );
}

// read one stable bounded private file
async function readStablePrivateFile(directory, name, maximumBytes, retainedLeaves) {
  let handle;

  try {
    handle = await open(
      pinnedPath(directory, name),
      constants.O_RDONLY
        | constants.O_NOFOLLOW
        | constants.O_NONBLOCK
        | constants.O_NOCTTY,
    );
    const before = await handle.stat({ bigint: true });
    requireInvariant(
      before.isFile()
        && before.uid === directory.identity.uid
        && (before.mode & 0o777n) === 0o600n
        && before.nlink === 1n
        && before.size > 0n
        && before.size <= BigInt(maximumBytes),
      "physical-custody.file",
      `${name} must be one bounded owner-private regular file`,
    );
    const chunks = [];
    let remaining = maximumBytes + 1;
    // read no more than the fixed cap plus one byte
    while (remaining > 0) {
      const chunk = Buffer.allocUnsafe(Math.min(65_536, remaining));
      const { bytesRead } = await handle.read(chunk, 0, chunk.length, null);

      // stop at the exact file end
      if (bytesRead === 0) {
        break;
      }
      chunks.push(chunk.subarray(0, bytesRead));
      remaining -= bytesRead;
    }
    const bytes = Buffer.concat(chunks);
    const after = await handle.stat({ bigint: true });
    requireInvariant(
      bytes.length <= maximumBytes
        && after.size === BigInt(bytes.length)
        && sameFileIdentity(before, after),
      "physical-custody.file",
      `${name} changed while being read`,
    );
    retainedLeaves.push({ directory, identity: before, name });
    await handle.close();
    handle = undefined;
    let replay;

    try {
      replay = await open(
        pinnedPath(directory, name),
        constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK,
      );
      requireInvariant(
        sameFileIdentity(before, await replay.stat({ bigint: true })),
        "physical-custody.file",
        `${name} changed after being read`,
      );
    } finally {
      // close one replay descriptor
      if (replay !== undefined) {
        await replay.close();
      }
    }
    return bytes;
  } catch (error) {
    throw classifyPathError(error, name);
  } finally {
    // close one interrupted read
    if (handle !== undefined) {
      await handle.close();
    }
  }
}

// parse one exact canonical JSON file
function parseCanonicalJson(bytes, label) {
  let value;

  try {
    value = JSON.parse(bytes.toString("utf8"));
  } catch (error) {
    throw fail("physical-custody.json", `${label} must contain valid JSON`, error);
  }
  requireInvariant(
    bytes.equals(canonicalReceiptBytes(value)),
    "physical-custody.canonical-json",
    `${label} must contain exact canonical JSON bytes`,
  );
  return value;
}

// retain one directory's exact opening membership
async function retainDirectory(directory, expectedMembers, retainedDirectories) {
  const members = (await readdir(pinnedPath(directory))).sort(compareText);
  requireInvariant(
    JSON.stringify(members) === JSON.stringify([...expectedMembers].sort(compareText)),
    "physical-custody.membership",
    `${directory.path} has unexpected members`,
  );
  retainedDirectories.push({ directory, identity: directory.identity, members });
}

// revalidate one pinned directory path entry
async function revalidatePinnedDirectory(parent, child, name) {
  let reopened;

  try {
    reopened = await open(
      pinnedPath(parent, name),
      constants.O_RDONLY
        | constants.O_DIRECTORY
        | constants.O_NOFOLLOW
        | constants.O_NONBLOCK,
    );
    requireInvariant(
      sameDirectoryIdentity(child.identity, await reopened.stat({ bigint: true })),
      "physical-custody.path",
      `${child.path} changed after admission`,
    );
  } finally {
    // close one replay directory
    if (reopened !== undefined) {
      await reopened.close();
    }
  }
}

// revalidate every retained custody object
async function revalidateCustody({ artifacts, retainedDirectories, retainedLeaves, root, slots }) {
  const reopenedRoot = await pinPrivateDirectory(root.path, root.identity.uid);

  try {
    requireInvariant(
      sameDirectoryIdentity(root.identity, reopenedRoot.identity),
      "physical-custody.path",
      "physical custody root changed after admission",
    );
  } finally {
    await reopenedRoot.handle.close();
  }
  await revalidatePinnedDirectory(root, slots, "slots");
  await revalidatePinnedDirectory(root, artifacts, "artifacts");
  // revalidate every retained file identity
  for (const leaf of retainedLeaves) {
    let handle;

    try {
      handle = await open(
        pinnedPath(leaf.directory, leaf.name),
        constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK,
      );
      requireInvariant(
        sameFileIdentity(leaf.identity, await handle.stat({ bigint: true })),
        "physical-custody.file",
        `${leaf.name} changed after custody admission`,
      );
    } finally {
      // close one retained replay
      if (handle !== undefined) {
        await handle.close();
      }
    }
  }
  // revalidate every exact directory membership
  for (const proof of retainedDirectories) {
    const current = await proof.directory.handle.stat({ bigint: true });
    const members = (await readdir(pinnedPath(proof.directory))).sort(compareText);
    requireInvariant(
      sameFileIdentity(proof.identity, current)
        && JSON.stringify(members) === JSON.stringify(proof.members),
      "physical-custody.membership",
      `${proof.directory.path} changed during custody admission`,
    );
  }
}

// validate the fixed production ancestor chain
async function validateProductionAncestors() {
  const ancestors = [
    ["/", 0n],
    ["/home", 0n],
    ["/home/ubuntu", PRODUCTION_UID],
    ["/home/ubuntu/.weather", PRODUCTION_UID],
    ["/home/ubuntu/.weather/backend-performance-evidence", PRODUCTION_UID],
  ];
  // validate every canonical ancestor independently
  for (const [path, expectedUid] of ancestors) {
    let metadata;

    try {
      metadata = await lstat(path, { bigint: true });
      requireInvariant(
        metadata.isDirectory()
          && !metadata.isSymbolicLink()
          && metadata.uid === expectedUid
          && (metadata.mode & 0o022n) === 0n
          && await realpath(path) === path,
        "physical-custody.ancestor",
        `${path} is not a safe canonical ancestor`,
      );
    } catch (error) {
      throw classifyPathError(error, path);
    }
  }
}

// validate one supplied noncanonical source descriptor
function validateSyntheticSource(source) {
  requireExactKeys(source, SYNTHETIC_SOURCE_KEYS, "source");
  requireExactKeys(source.sourceIdentity, SOURCE_IDENTITY_KEYS, "source.sourceIdentity");
  requireInvariant(
    source.authority === "synthetic-test-only"
      && source.canonicalEligible === false
      && SHA256_PATTERN.test(source.receiptSha256),
    "physical-custody.source-authority",
    "synthetic source cannot inject canonical authority",
  );
  // validate every digest-shaped source identity
  for (const key of SOURCE_IDENTITY_KEYS.filter(
    // retain only source digest keys
    (value) => value.endsWith("Sha256"),
  )) {
    requireInvariant(
      SHA256_PATTERN.test(source.sourceIdentity[key]),
      "physical-custody.source-authority",
      `source.sourceIdentity.${key} must be one lowercase sha256`,
    );
  }
  // validate every opaque text source identity
  for (const key of ["release", "schemaRelease", "sourceRevision"]) {
    const value = source.sourceIdentity[key];
    requireInvariant(
      typeof value === "string"
        && value.length > 0
        && value.length <= 256
        && value.trim() === value,
      "physical-custody.source-authority",
      `source.sourceIdentity.${key} must be one bounded identity`,
    );
  }
  return source;
}

// bind one manifest to its separately admitted source descriptor
function bindManifestSource(manifest, source) {
  requireInvariant(
    isRecord(manifest?.source) && isRecord(manifest?.measurement),
    "physical-custody.source-binding",
    "manifest lacks the separately admitted source binding fields",
  );
  requireInvariant(
    manifest.source.liveStatusReceiptSha256 === source.receiptSha256,
    "physical-custody.source-binding",
    "manifest source receipt differs from separately admitted source custody",
  );
  // bind every canonical source identity independently
  for (const key of MANIFEST_SOURCE_BINDINGS) {
    requireInvariant(
      manifest.source[key] === source.sourceIdentity[key],
      "physical-custody.source-binding",
      `manifest source ${key} differs from separately admitted source custody`,
    );
  }
  requireInvariant(
    manifest?.measurement?.targetHostReceiptSha256
      === source.sourceIdentity.targetHostReceiptSha256,
    "physical-custody.source-binding",
    "measurement target host differs from separately admitted source custody",
  );
}

// collect every raw physical artifact reference
function collectArtifactReferences(manifest, slotReceipts) {
  const references = new Set();
  // retain every manifest-owned physical input
  for (const [section, key] of MANIFEST_ARTIFACT_KEYS) {
    references.add(manifest[section][key]);
  }
  // retain every lifecycle-owned physical input
  for (const slot of slotReceipts) {
    // retain each exact lifecycle reference
    for (const lifecycle of slot.lifecycles) {
      references.add(lifecycle.topologySha256);
      references.add(lifecycle.limitsSha256);
      references.add(lifecycle.cachePolicySha256);
      references.add(lifecycle.clientPacketSha256);
      references.add(lifecycle.targetPacketSha256);
      // retain disposable fixture identity only
      if (lifecycle.fixtureIdentitySha256 !== null) {
        references.add(lifecycle.fixtureIdentitySha256);
      }
      // retain each resource observation independently
      for (const resourceSha256 of lifecycle.resourceReceiptSha256s) {
        references.add(resourceSha256);
      }
    }
  }
  requireInvariant(
    references.size > 0 && references.size <= MAX_ARTIFACT_COUNT,
    "physical-custody.artifact-count",
    "physical artifact reference count exceeds the fixed custody bound",
  );
  // reject malformed content identities before filesystem selection
  for (const reference of references) {
    requireInvariant(
      typeof reference === "string" && SHA256_PATTERN.test(reference),
      "physical-custody.artifact-reference",
      "physical session contains a malformed artifact reference",
    );
  }
  return [...references].sort(compareText);
}

// read one complete physical session from an admitted root
async function readPhysicalSession(rootPath, source, canonicalSourceBound, expectedUid) {
  const retainedLeaves = [];
  const retainedDirectories = [];
  let root;
  let slots;
  let artifacts;

  try {
    root = await pinPrivateDirectory(rootPath, expectedUid);
    slots = await pinPrivateChildDirectory(root, "slots");
    artifacts = await pinPrivateChildDirectory(root, "artifacts");
    await retainDirectory(root, ROOT_MEMBERS, retainedDirectories);
    await retainDirectory(slots, SLOT_MEMBERS, retainedDirectories);
    const manifestBytes = await readStablePrivateFile(
      root,
      "manifest.json",
      MAX_MANIFEST_BYTES,
      retainedLeaves,
    );
    const terminalRowsBytes = await readStablePrivateFile(
      root,
      "terminal-rows.json",
      MAX_TERMINAL_ROWS_BYTES,
      retainedLeaves,
    );
    const manifest = parseCanonicalJson(manifestBytes, "manifest.json");
    const terminalRowsDocument = parseCanonicalJson(
      terminalRowsBytes,
      "terminal-rows.json",
    );
    requireExactKeys(
      terminalRowsDocument,
      ["enteredIncompleteAttemptIds", "terminalRows"],
      "terminal-rows.json",
    );
    requireInvariant(
      Array.isArray(terminalRowsDocument.enteredIncompleteAttemptIds)
        && terminalRowsDocument.enteredIncompleteAttemptIds.length === 0
        && Array.isArray(terminalRowsDocument.terminalRows),
      "physical-custody.incomplete",
      "physical session must stop rather than admit an incomplete response",
    );
    const slotReceipts = [];
    const slotReceiptBytesByRunSlotId = new Map();
    // read each fixed run slot in order
    for (const runSlotId of RUN_SLOT_IDS) {
      const bytes = await readStablePrivateFile(
        slots,
        `${runSlotId}.json`,
        MAX_SLOT_BYTES,
        retainedLeaves,
      );
      slotReceiptBytesByRunSlotId.set(runSlotId, bytes);
      slotReceipts.push(parseCanonicalJson(bytes, `${runSlotId}.json`));
    }

    const structural = validateBackendPerformancePhysicalSessionBundle({
      manifest,
      slotReceipts,
      terminalRows: terminalRowsDocument.terminalRows,
    });
    bindManifestSource(manifest, source);
    const artifactReferences = collectArtifactReferences(manifest, slotReceipts);
    const expectedArtifactMembers = artifactReferences.map(
      // derive one exact content-addressed filename
      (reference) => `${reference}.bin`,
    );
    await retainDirectory(artifacts, expectedArtifactMembers, retainedDirectories);
    const artifactBytesBySha256 = new Map();
    let totalArtifactBytes = 0;
    // verify each exact raw artifact without interpreting its semantics
    for (const reference of artifactReferences) {
      const remainingArtifactBytes = MAX_TOTAL_ARTIFACT_BYTES - totalArtifactBytes;
      const bytes = await readStablePrivateFile(
        artifacts,
        `${reference}.bin`,
        Math.min(MAX_ARTIFACT_BYTES, remainingArtifactBytes),
        retainedLeaves,
      );
      totalArtifactBytes += bytes.length;
      requireInvariant(
        totalArtifactBytes <= MAX_TOTAL_ARTIFACT_BYTES,
        "physical-custody.artifact-size",
        "physical artifacts exceed the fixed aggregate custody bound",
      );
      requireInvariant(
        sha256(bytes) === reference,
        "physical-custody.artifact-digest",
        `${reference}.bin does not match its content address`,
      );
      artifactBytesBySha256.set(reference, bytes);
    }
    await revalidateCustody({
      artifacts,
      retainedDirectories,
      retainedLeaves,
      root,
      slots,
    });
    return {
      artifactReferences,
      canonicalSourceBound,
      contractVersion: BACKEND_PERFORMANCE_PHYSICAL_CUSTODY_VERSION,
      nativeEligible: false,
      officialTarget: null,
      rawCustody: {
        artifactBytesBySha256,
        manifestBytes,
        slotReceiptBytesByRunSlotId,
        terminalRowsBytes,
      },
      source,
      structural,
    };
  } finally {
    // close child directories before their parent
    if (artifacts !== undefined) {
      await artifacts.handle.close();
    }
    // close the slot directory after reads
    if (slots !== undefined) {
      await slots.handle.close();
    }
    // close the root last
    if (root !== undefined) {
      await root.handle.close();
    }
  }
}

// read only the fixed production physical session after canonical source admission
export async function readBackendPerformancePhysicalSession() {
  // reject caller-selected paths and authority adapters
  if (arguments.length !== 0) {
    throw fail(
      "physical-custody.arguments",
      "production physical session reader accepts no caller-selected input",
    );
  }
  const source = await readCanonicalPerformanceBaselineSource();
  requireInvariant(
    source?.authority === "main-fixed-custody-baseline"
      && source.canonicalEligible === true
      && isRecord(source.sourceIdentity),
    "physical-custody.source-authority",
    "fixed canonical source custody is unavailable",
  );
  await validateProductionAncestors();
  return readPhysicalSession(PRODUCTION_ROOT, source, true, PRODUCTION_UID);
}

// read one owner-private synthetic fixture without canonical authority
export async function readSyntheticBackendPerformancePhysicalSession(input) {
  requireInvariant(
    arguments.length === 1,
    "physical-custody.arguments",
    "synthetic physical session reader accepts one input record",
  );
  requireExactKeys(input, ["rootDir", "source"], "input");
  requireInvariant(
    typeof input.rootDir === "string"
      && isAbsolute(input.rootDir)
      && input.rootDir !== PRODUCTION_ROOT,
    "physical-custody.source-authority",
    "synthetic reader cannot select the fixed production root",
  );
  const source = validateSyntheticSource(input.source);
  const canonicalRoot = await realpath(input.rootDir).catch(
    // preserve one closed invalid-root result
    (error) => { throw classifyPathError(error, input.rootDir); },
  );
  requireInvariant(
    canonicalRoot === input.rootDir,
    "physical-custody.path",
    "synthetic custody root must be one canonical absolute path",
  );
  const uid = typeof process.getuid === "function"
    ? BigInt(process.getuid())
    : (await lstat(canonicalRoot, { bigint: true })).uid;
  return readPhysicalSession(canonicalRoot, source, false, uid);
}
