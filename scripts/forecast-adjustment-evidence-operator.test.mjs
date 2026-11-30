import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const dispatcher = fileURLToPath(new URL("./forecast-adjustment-evidence-operator.sh", import.meta.url));

// provide controlled standalone executables without invoking either real backend
function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "weather-evidence-dispatch-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const native = join(root, "weather-evidence");
  writeFileSync(native, "#!/bin/sh\nprintf 'rust:%s\\n' \"$@\"\nexit \"${NATIVE_STATUS:-0}\"\n", { mode: 0o700 });
  writeFileSync(join(root, "npm"), "#!/bin/sh\nprintf 'build:%s\\n' \"$*\"\n", { mode: 0o700 });
  writeFileSync(join(root, "node"), "#!/bin/sh\nprintf 'node:%s\\n' \"$@\"\n", { mode: 0o700 });

  // preserve exact argument boundaries and subprocess status
  return (generation, args, overrides = {}) => {
    const env = {
      ...process.env,
      PATH: root + delimiter + process.env.PATH,
      BASH_ENV: "/dev/null",
      WEATHER_RUNTIME_GENERATION: generation,
      WEATHER_EVIDENCE_OPERATOR_BIN: native,
      ...overrides,
    };
    return spawnSync("bash", [dispatcher, ...args], {
      env, encoding: "utf8",
    });
  };
}

test("rust-v1 dispatches all retained operators without invoking Node or npm", (t) => {
  const run = fixture(t);
  // keep each explicit flag and argument intact through the dispatcher
  for (const [args, verb] of [
    [["evaluate"], "evaluate-local"],
    [["evaluate-retained"], "evaluate-retained"],
    [["bundle"], "stage-retained-bundle"],
    [["performance"], "performance"],
    [["evidence", "verify"], "verify-retained"],
    [["evidence", "promote"], "promote-retained"],
  ]) {
    const result = run("rust-v1", [...args, "--example", "two words"]);
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, `rust:${verb}\nrust:--example\nrust:two words\n`);
  }
  const refused = run("rust-v1", ["evaluate-retained"], { NATIVE_STATUS: "2" });
  assert.equal(refused.status, 2);
  assert.equal(refused.stdout, "rust:evaluate-retained\n");
});

test("node-v1 and the default retain the predecessor; unknown generations refuse", (t) => {
  const run = fixture(t);
  // explicit rollback and the unset predecessor share the same command path
  for (const generation of ["node-v1", ""]) {
    const result = run(generation, ["evidence", "verify", "--qualification-sha256", "test"]);
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout,
      "build:run build --workspace @weather/worker\n" +
      "node:apps/worker/dist/forecast-adjustment-evidence-cli.js\n" +
      "node:verify\nnode:--qualification-sha256\nnode:test\n");
  }
  const unknown = run("unrecognized", ["bundle"]);
  assert.equal(unknown.status, 1);
  assert.equal(unknown.stdout, "");
});
