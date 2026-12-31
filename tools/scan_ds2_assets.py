import os
import csv
import json
import time
from pathlib import Path
from collections import Counter, defaultdict

RAW = Path(r"C:\ds2_raw")
PROJECT = Path(r"C:\dev\ds2psp")
OUT = PROJECT / "build" / "inventory"

# Known source formats and their current conversion status.
FORMAT_INFO = {
    ".dcx": ("Compressed container", "Inspect payload; not directly converted"),
    ".nsa": ("Animation", "Decoder exists; needs validation"),
    ".flv": ("3D model", "Soulstruct model conversion exists"),
    ".flver": ("3D model", "Needs converter integration"),
    ".dds": ("Texture", "Pillow texture conversion exists"),
    ".tpf": ("Texture archive", "Needs archive extraction/integration"),
    ".tpfbhd": ("Texture archive index", "Paired archive; inspect"),
    ".tpfbdt": ("Texture archive data", "Paired archive; inspect"),
    ".msb": ("Map placements", "Existing map cooker support"),
    ".mapbhd": ("Map archive index", "Paired archive; inspect"),
    ".mapbdt": ("Map archive data", "Paired archive; inspect"),
    ".hkx": ("Collision/physics/animation", "Partial collision tooling; investigate"),
    ".hkxbhd": ("Collision archive index", "Paired archive; inspect"),
    ".hkxbdt": ("Collision archive data", "Paired archive; inspect"),
    ".hkxpwv": ("Havok auxiliary data", "Needs investigation"),
    ".nmb": ("Skeleton/rig data", "Rig reader exists; needs validation"),
    ".ogg": ("Audio", "Audio conversion needed"),
    ".acb": ("Audio bank", "Needs extraction and conversion"),
    ".mp4": ("Video", "Existing PSP video asset workflow"),
    ".xml": ("Metadata", "Potential archive metadata"),
    ".bnd": ("Binder archive", "Needs archive integration"),
    ".flo": ("UI flow", "Needs investigation"),
    ".fmg": ("Text/localization", "Needs investigation"),
    ".ccm": ("Font data", "Needs investigation"),
    ".flvpwv": ("Model auxiliary data", "Needs investigation"),
    ".gibhd": ("Archive index", "Paired archive; inspect"),
    ".gibdt": ("Archive data", "Paired archive; inspect"),
    ".ngp": ("Unknown game format", "Needs investigation"),
    ".txt": ("Text", "Readable source"),
}

PAIR_TYPES = {
    ".tpfbhd": ".tpfbdt",
    ".mapbhd": ".mapbdt",
    ".hkxbhd": ".hkxbdt",
    ".gibhd": ".gibdt",
}

def classify(path):
    name = path.name.lower()
    ext = path.suffix.lower()

    # DCX is a wrapper. Preserve the inner extension as a useful hint.
    if ext == ".dcx":
        inner = Path(path.stem).suffix.lower()
        if inner:
            return inner, "Compressed " + inner.lstrip(".").upper(), (
                "DCX wrapper; decompress and route by payload"
            )
        return ext, *FORMAT_INFO[ext]

    return ext, *FORMAT_INFO.get(
        ext, ("Unknown", "No converter registered")
    )

def main():
    if not RAW.is_dir():
        raise SystemExit(f"Raw asset directory not found: {RAW}")

    OUT.mkdir(parents=True, exist_ok=True)

    records = []
    ext_counts = Counter()
    folder_counts = Counter()
    category_counts = Counter()
    total_bytes = 0

    files = sorted(p for p in RAW.rglob("*") if p.is_file())

    for path in files:
        try:
            size = path.stat().st_size
        except OSError:
            continue

        ext, category, status = classify(path)
        relative = path.relative_to(RAW).as_posix()
        folder = path.relative_to(RAW).parts[0]

        records.append({
            "path": str(path),
            "relative_path": relative,
            "folder": folder,
            "filename": path.name,
            "extension": path.suffix.lower(),
            "payload_hint": ext,
            "category": category,
            "size_bytes": size,
            "size_mb": round(size / (1024 * 1024), 3),
            "conversion_status": status,
        })

        ext_counts[path.suffix.lower() or "(no extension)"] += 1
        folder_counts[folder] += 1
        category_counts[category] += 1
        total_bytes += size

    # Detect whether archive index files have their matching data files.
    by_path = {Path(r["path"]).resolve(): r for r in records}
    pairs = []

    for record in records:
        ext = Path(record["path"]).suffix.lower()
        if ext not in PAIR_TYPES:
            continue

        expected = Path(record["path"]).with_suffix(PAIR_TYPES[ext])
        exists = expected.resolve() in by_path

        pairs.append({
            "index_file": record["relative_path"],
            "expected_data_file": expected.relative_to(RAW).as_posix(),
            "pair_found": exists,
        })

    manifest = {
        "source_root": str(RAW),
        "generated_unix": int(time.time()),
        "file_count": len(records),
        "total_bytes": total_bytes,
        "total_gb": round(total_bytes / (1024 ** 3), 3),
        "files": records,
        "archive_pairs": pairs,
    }

    json_path = OUT / "asset_manifest.json"
    csv_path = OUT / "asset_manifest.csv"
    summary_path = OUT / "inventory_summary.txt"

    json_path.write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8"
    )

    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)

    lines = [
        "DS2PSP ASSET INVENTORY",
        "======================",
        f"Source: {RAW}",
        f"Files: {len(records):,}",
        f"Total size: {total_bytes / (1024 ** 3):.3f} GB",
        "",
        "FILES BY EXTENSION",
        "------------------",
    ]

    for ext, count in ext_counts.most_common():
        lines.append(f"{ext:16} {count:6,}")

    lines += ["", "FILES BY SOURCE FOLDER", "----------------------"]

    for folder, count in folder_counts.most_common():
        lines.append(f"{folder:24} {count:6,}")

    lines += ["", "FILES BY CATEGORY", "-----------------"]

    for category, count in category_counts.most_common():
        lines.append(f"{category:32} {count:6,}")

    found = sum(1 for p in pairs if p["pair_found"])
    missing = len(pairs) - found

    lines += [
        "",
        "ARCHIVE PAIR CHECK",
        "------------------",
        f"Index files checked: {len(pairs)}",
        f"Matching data files: {found}",
        f"Missing data files: {missing}",
        "",
        "Reports:",
        str(json_path),
        str(csv_path),
        str(summary_path),
    ]

    summary_path.write_text("\n".join(lines), encoding="utf-8")

    print("\n".join(lines))
    print("\nInventory complete. No source assets were modified.")

if __name__ == "__main__":
    main()
