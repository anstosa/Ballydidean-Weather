import { spawnSync } from "node:child_process";
import { copyFileSync } from "node:fs";
import { readFile, readdir } from "node:fs/promises";
import { dirname, extname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";

const repositoryRoot = resolve(import.meta.dirname, "..");
const contractsPackage = "@weather/contracts";
const javaScriptExtensions = new Set([".cjs", ".js", ".mjs"]);

// read the declared local workspaces without adding a package dependency
export async function discoverWorkspaces(root) {
  const directory = root instanceof URL ? fileURLToPath(root) : root;
  const workspaces = [];

  // inspect both workspace parent directories
  for (const parent of ["apps", "packages"]) {
    const entries = await readdir(join(directory, parent), { withFileTypes: true });

    // load each package manifest once
    for (const entry of entries) {
      // ignore non-workspace files
      if (!entry.isDirectory()) {
        continue;
      }

      const path = join(parent, entry.name);
      const manifest = JSON.parse(await readFile(join(directory, path, "package.json"), "utf8"));
      workspaces.push({
        dependencies: Object.keys(manifest.dependencies ?? {}).filter((name) => name.startsWith("@weather/")),
        name: manifest.name,
        path,
      });
    }
  }

  return workspaces;
}

// sort the package graph before invoking any compiler
export function orderWorkspaces(workspaces) {
  const packages = new Map();

  // reject ambiguous workspace names
  for (const workspace of workspaces) {
    // stop before compiling a duplicate
    if (packages.has(workspace.name)) {
      throw new Error(`duplicate workspace ${workspace.name}`);
    }

    packages.set(workspace.name, workspace);
  }

  const ordered = [];
  const visiting = new Set();
  const completed = new Set();

  // visit dependencies before their consumer
  function visit(name) {
    // reject a dependency cycle
    if (visiting.has(name)) {
      throw new Error(`workspace dependency cycle at ${name}`);
    }

    // skip an already ordered workspace
    if (completed.has(name)) {
      return;
    }

    const workspace = packages.get(name);

    // reject a missing local package
    if (workspace === undefined) {
      throw new Error(`unknown workspace ${name}`);
    }

    visiting.add(name);

    // sort dependencies to keep the build stable
    for (const dependency of [...workspace.dependencies].sort()) {
      visit(dependency);
    }

    visiting.delete(name);
    completed.add(name);
    ordered.push(workspace);
  }

  // visit every workspace exactly once
  for (const name of [...packages.keys()].sort()) {
    visit(name);
  }

  return ordered;
}

// execute one compiler command per ordered workspace
export async function buildWorkspaces(workspaces, runWorkspace) {
  const ordered = orderWorkspaces(workspaces);

  // fail before attempting a downstream compilation
  for (const workspace of ordered) {
    await runWorkspace(workspace);
  }
}

// reject emitted references to the type-only package before building runtime images
export async function assertNoRuntimeContractImports(workspaces, root = repositoryRoot) {
  const contractPaths = [
    join(root, "packages", "contracts"),
    join(root, "node_modules", contractsPackage),
  ].map((path) => resolve(path));
  let checked = 0;

  // scan each real compiler output independently of the source import rules
  for (const workspace of workspaces) {
    const entries = await readdir(join(root, workspace.path, "dist"), {
      recursive: true,
      withFileTypes: true,
    });
    const files = entries
      .filter((entry) => entry.isFile() && javaScriptExtensions.has(extname(entry.name)))
      .map((entry) => join(entry.parentPath, entry.name))
      .sort();

    // use the existing compiler scanner to distinguish imports from strings and comments
    for (const file of files) {
      const content = await readFile(file, "utf8");
      const references = ts.preProcessFile(content, true, true).importedFiles;
      // include direct package paths as well as relative aliases to its sources or output
      for (const { fileName: specifier } of references) {
        const target = specifier.startsWith("file:")
          ? fileURLToPath(specifier)
          : isAbsolute(specifier) || specifier.startsWith(".")
            ? resolve(dirname(file), specifier)
            : "";
        // report the concrete output file that needs a type-only source import
        if (specifier === contractsPackage || specifier.startsWith(contractsPackage + "/") ||
          contractPaths.some((path) => target === path || target.startsWith(path + sep))) {
          throw new Error(`${relative(root, file).split(sep).join("/")}: runtime import of the type-only contracts package: ${specifier}`);
        }
      }
      checked++;
    }
  }

  return checked;
}

// copy reviewed non-typescript runtime assets after their workspace compiles
export function copyWorkspaceRuntimeAssets(workspace, root = repositoryRoot) {
  // keep the public maintenance contract in the web build output
  if (workspace.name === "@weather/web") {
    copyFileSync(
      join(root, workspace.path, "src", "adjustment-maintenance-contract.mjs"),
      join(root, workspace.path, "dist", "adjustment-maintenance-contract.mjs"),
    );
  }
}

// run one admitted build step in the repository and preserve its failure
function runBuildStep(args, name) {
  const result = spawnSync(process.execPath, args, {
    cwd: repositoryRoot,
    stdio: "inherit",
  });

  // preserve launch failure as the build result
  if (result.error !== undefined) {
    throw result.error;
  }

  // stop on a nonzero exit or termination signal
  if (result.status !== 0) {
    throw new Error(`build failed for ${name}: ${result.signal ?? result.status}`);
  }
}

// compile declarations and JavaScript in the same typechecked pass
function compileWorkspace(workspace) {
  const compiler = join(repositoryRoot, "node_modules", "typescript", "bin", "tsc");
  runBuildStep([compiler, "-p", join(workspace.path, "tsconfig.json")], workspace.name);
  copyWorkspaceRuntimeAssets(workspace);
}

// run only when invoked as the root build command
if (process.argv[1] !== undefined && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  // allow one explicit developer regeneration before the ordinary compilation
  if (args.length === 1 && args[0] === "--regenerate-contracts") {
    runBuildStep(["scripts/generate-rust-contracts.mjs", "--write"], "generated Rust contracts");
  } else if (args.length !== 0) {
    // reject unknown options before inspecting or writing outputs
    throw new Error("usage: node scripts/build-workspaces.mjs [--regenerate-contracts]");
  }
  const workspaces = await discoverWorkspaces(repositoryRoot);
  await buildWorkspaces(workspaces, compileWorkspace);
  const checked = await assertNoRuntimeContractImports(workspaces);
  process.stdout.write(`Checked ${checked} emitted JavaScript files for runtime contracts imports.\n`);
}
