import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import test from "node:test";
import { promisify } from "node:util";

import { startPostgres, stopPostgres } from "./postgres-harness.mjs";

const executeFile = promisify(execFile);

// verify disposable database cleanup removes the exact anonymous data volume
test("stopping PostgreSQL removes its anonymous data volume", { timeout: 300_000 }, async () => {
  const server = await startPostgres(17, "volume-cleanup");
  let volume;

  try {
    const { stdout } = await executeFile(
      "docker",
      ["inspect", "--format", "{{json .Mounts}}", server.name],
      { timeout: 10_000 },
    );
    const mounts = JSON.parse(stdout);
    const dataMount = mounts.find((mount) => mount.Destination === "/var/lib/postgresql/data");
    assert.equal(dataMount?.Type, "volume");
    assert.ok(typeof dataMount.Name === "string" && dataMount.Name.length > 0);
    volume = dataMount.Name;

    await stopPostgres(server);
    const { stdout: volumeNames } = await executeFile(
      "docker",
      ["volume", "ls", "--quiet", "--filter", `name=${volume}`],
      { timeout: 10_000 },
    );
    assert.ok(!volumeNames.split(/\r?\n/u).includes(volume), "anonymous data volume remains");
  } finally {
    await stopPostgres(server);
    // clean the exact test volume even when the regression assertion fails
    if (volume) {
      await executeFile("docker", ["volume", "rm", volume], { timeout: 30_000 }).catch(
        () => undefined,
      );
    }
  }
});
