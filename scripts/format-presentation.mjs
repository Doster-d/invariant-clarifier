// Run tex-fmt with the presentation settings and preserve the repository's LF newlines.
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const localTool = join(root, ".tools", "tex-fmt", process.platform === "win32" ? "tex-fmt.exe" : "tex-fmt");
const executable = existsSync(localTool) ? localTool : "tex-fmt";
const config = join(root, "docs", "presentation", "tex-fmt.toml");

function format(source) {
  const result = spawnSync(executable, ["--config", config, "--stdin"], {
    input: source,
    encoding: "utf8",
    windowsHide: true,
    maxBuffer: 8 * 1024 * 1024,
  });
  if (result.error || result.status !== 0) {
    throw new Error(result.error?.message || result.stderr || "tex-fmt failed");
  }
  if (result.stderr) process.stderr.write(result.stderr);
  return result.stdout.replace(/\r\n/g, "\n");
}

try {
  const args = process.argv.slice(2);
  if (args.length === 1 && args[0] === "--stdin") {
    process.stdout.write(format(readFileSync(0, "utf8")));
  } else {
    const check = args[0] === "--check";
    const files = check ? args.slice(1) : args;
    if (!files.length || files.some((file) => file.startsWith("--"))) {
      throw new Error("Usage: node scripts/format-presentation.mjs [--check] file.tex ... | --stdin");
    }
    for (const file of files) {
      const path = resolve(file);
      const source = readFileSync(path, "utf8");
      const formatted = format(source);
      if (source === formatted) continue;
      if (check) {
        process.stderr.write(`Formatting required: ${file}\n`);
        process.exitCode = 1;
      } else {
        writeFileSync(path, formatted, "utf8");
      }
    }
  }
} catch (error) {
  process.stderr.write(`${error.message}\n`);
  process.exitCode = 1;
}
