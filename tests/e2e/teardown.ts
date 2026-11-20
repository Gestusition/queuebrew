import { rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, resolve } from "node:path";

export default function teardown() {
  const directory = process.env.QUEUEBREW_E2E_DATA_DIRECTORY;
  if (!directory) return;
  const target = resolve(directory);
  if (dirname(target) !== resolve(tmpdir()) || !basename(target).startsWith("queuebrew-e2e-")) {
    throw new Error(`Refusing to remove unexpected E2E data directory: ${target}`);
  }
  rmSync(target, { recursive: true, force: true });
}
