"""One-file save of everything: the workspace and every data file it refers to, as a ZIP.

    workspace.cwb   the workspace (gates, transforms, compensation, keywords, tables ...), pointing at files/
    files/<name>    each sample's file as it is on disk: the measured FCS / CSV, and the derived FCS that hold
                    merged samples, corrected samples, UMAP coordinates and cluster numbers
    client.json     settings the browser keeps (the tables of the guided analysis), restored on opening

Opening unpacks the ZIP into a folder and loads the workspace from there, so the work continues on another
computer, or after the original files moved. The data files are copied byte for byte.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from . import workspace
from .lang import tr
from .engine import Engine

WORKSPACE, CLIENT, FILES = "workspace.cwb", "client.json", "files/"


def write(engine: Engine, dst: Path, client: dict | None = None) -> dict:
    """Write the bundle to `dst`. Returns {"samples", "bytes"}."""
    if not engine.samples:
        raise ValueError(tr("保存するサンプルがありません", "There are no samples to save"))
    tmp = dst.with_suffix(".cwb.tmp")
    workspace.save(engine, tmp)
    doc = json.loads(tmp.read_text())
    tmp.unlink()
    names: dict[str, str] = {}  # source path -> name inside files/
    for entry in doc["samples"]:
        src = entry["path"]
        if src not in names:
            name, n = Path(src).name, 1
            while name in names.values():
                n += 1
                name = f"{Path(src).stem}_{n}{Path(src).suffix}"
            names[src] = name
        entry["path"] = entry["relative_path"] = FILES + names[src]
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as z:
        z.writestr(WORKSPACE, json.dumps(doc, ensure_ascii=False, indent=1))
        z.writestr(CLIENT, json.dumps(client or {}, ensure_ascii=False))
        for src, name in names.items():
            if not Path(src).is_file():
                raise ValueError(tr(f"ファイルが見つかりません: {src}", f"File not found: {src}"))
            z.write(src, FILES + name)
    return {"samples": len(doc["samples"]), "files": len(names), "bytes": dst.stat().st_size}


def extract(src: Path, into: Path) -> tuple[Path, dict]:
    """Unpack a bundle into the (new) folder `into`. Only the members a bundle has are taken, by plain name:
    nothing can be written outside the folder. Returns (path of the workspace file, the browser settings)."""
    with zipfile.ZipFile(src) as z:
        members = z.namelist()
        if WORKSPACE not in members:
            raise ValueError(tr("IrisFlow のまとめて保存したファイル(ZIP)ではありません", "This is not a ZIP file made with IrisFlow's Save everything"))
        into.mkdir(parents=True, exist_ok=False)
        (into / "files").mkdir()
        client = {}
        for m in members:
            if m == WORKSPACE:
                (into / WORKSPACE).write_bytes(z.read(m))
            elif m == CLIENT:
                try:
                    client = json.loads(z.read(m))
                except ValueError:
                    client = {}
            elif m.startswith(FILES) and "/" not in m[len(FILES):] and "\\" not in m and m[len(FILES):] not in ("", ".", ".."):
                with z.open(m) as fin, open(into / "files" / m[len(FILES):], "wb") as fout:
                    while chunk := fin.read(1 << 20):
                        fout.write(chunk)
    return into / WORKSPACE, client if isinstance(client, dict) else {}
