import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("./format-presentation.mjs", import.meta.url));
const source = String.raw`\emph{keep   the  spacing}` + "\n\n";

function format(cwd, args) {
  const result = spawnSync(process.execPath, [script, ...args], {
    cwd,
    input: source,
    encoding: "utf8",
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

for (const document of ["PPP", "EPP"]) {
  const directory = fileURLToPath(new URL(`../docs/${document.toLowerCase()}/`, import.meta.url));

  test(`standalone stdin preserves the ${document} source`, () => {
    assert.equal(format(directory, ["--stdin"]), source);
  });

  test(`LaTeX Workshop's newline trimming does not alter the ${document} source`, () => {
    const output = format(directory, ["--editor", "--stdin"]);
    assert.equal(output.replace(/\n\n$/, "\n"), source);
  });

  test(`the CLI recognizes ${document} through a symlinked path`, (t) => {
    const scratch = mkdtempSync(join(tmpdir(), "proposal-format-"));
    t.after(() => rmSync(scratch, { recursive: true, force: true }));
    const alias = join(scratch, "alias");
    symlinkSync(directory, alias, "junction");
    assert.equal(format(scratch, ["--check", join(alias, `${document}_Alekseev_DA.tex`)]), "");
  });
}
