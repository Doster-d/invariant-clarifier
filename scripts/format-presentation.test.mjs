import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const script = fileURLToPath(new URL("./format-presentation.mjs", import.meta.url));
const ppp = fileURLToPath(new URL("../docs/ppp/", import.meta.url));
const source = String.raw`\emph{keep   the  spacing}` + "\n\n";

function format(args) {
  const result = spawnSync(process.execPath, [script, ...args], {
    cwd: ppp,
    input: source,
    encoding: "utf8",
  });
  assert.equal(result.status, 0, result.stderr);
  return result.stdout;
}

test("standalone stdin preserves the PPP source", () => {
  assert.equal(format(["--stdin"]), source);
});

test("LaTeX Workshop's newline trimming does not alter the PPP source", () => {
  const output = format(["--editor", "--stdin"]);
  assert.equal(output.replace(/\n\n$/, "\n"), source);
});

test("the CLI recognizes PPP through a symlinked path", (t) => {
  const scratch = mkdtempSync(join(tmpdir(), "ppp-format-"));
  t.after(() => rmSync(scratch, { recursive: true, force: true }));
  const alias = join(scratch, "alias");
  symlinkSync(ppp, alias, "junction");
  assert.equal(format(["--check", join(alias, "main.tex")]), "");
});
