// Sous Windows, Next écrit « __next.a/b/__PAGE__.txt » alors que le navigateur demande
// « __next.a.b.__PAGE__.txt » : sans ce renommage, chaque préchargement de page échoue (404).
import { readdirSync, renameSync, rmSync } from "node:fs";
import { dirname, join, relative, sep } from "node:path";

const root = "out";
const entries = readdirSync(root, { recursive: true, withFileTypes: true });
const folders = entries.filter((entry) => entry.isDirectory() && entry.name.startsWith("__next."));

for (const folder of folders) {
  const path = join(folder.parentPath, folder.name);
  for (const file of readdirSync(path, { recursive: true, withFileTypes: true })) {
    if (!file.isFile()) continue;
    const source = join(file.parentPath, file.name);
    renameSync(source, join(dirname(path), relative(dirname(path), source).split(sep).join(".")));
  }
  rmSync(path, { recursive: true });
}
