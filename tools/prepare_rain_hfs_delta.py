#!/usr/bin/env python3
"""Stage changed 4 KiB ranges from a QEMU overlay of the Redmi iOS image."""

import argparse
import hashlib
import json
from pathlib import Path


BLOCK = 4096
MAX_DELTA = 512 * 1024**2
BASE_SIZE = 16 * 1024**3


def generate(original, overlay, mapping, destination):
    if original.stat().st_size != BASE_SIZE:
        raise ValueError("unexpected iOS backup size")
    changes = [entry for entry in json.loads(mapping.read_text()) if entry["depth"] == 0]
    groups = []
    end = 0
    for entry in changes:
        start, length = entry["start"], entry["length"]
        if start < end or start % BLOCK or length <= 0 or length % BLOCK or start + length > BASE_SIZE:
            raise ValueError("overlay extents are out of range or overlap")
        if not entry["zero"] and (not entry["data"] or entry["compressed"] or "offset" not in entry):
            raise ValueError("expected an uncompressed QCOW2 data extent")
        if groups and start - end <= 65536:
            groups[-1].append(entry)
        else:
            groups.append([entry])
        end = start + length

    length = sum(group[-1]["start"] + group[-1]["length"] - group[0]["start"] for group in groups)
    if not 0 < length <= MAX_DELTA:
        raise ValueError("overlay size is outside the expected range")

    destination.mkdir()
    with (destination / "patch.bin").open("xb") as patch, (destination / "ranges.txt").open("x") as manifest:
        with original.open("rb") as base, overlay.open("rb") as qcow:
            for group in groups:
                start = group[0]["start"]
                end = group[-1]["start"] + group[-1]["length"]
                base.seek(start)
                old = base.read(end - start)
                changed = bytearray(old)
                for entry in group:
                    count = entry["length"]
                    offset = entry["start"] - start
                    if entry["zero"]:
                        data = bytes(count)
                    else:
                        qcow.seek(entry["offset"])
                        data = qcow.read(count)
                        if len(data) != count:
                            raise ValueError("QCOW2 data is truncated")
                    changed[offset:offset + count] = data
                if old == changed:
                    continue
                target, blocks, source = start // BLOCK, (end - start) // BLOCK, patch.tell() // BLOCK
                before, after = hashlib.sha256(old).hexdigest(), hashlib.sha256(changed).hexdigest()
                manifest.write(f"{target} {blocks} {source} {before} {after}\n")
                patch.write(changed)
    print(f"{len(groups)} groups, {length} bytes before unchanged-range filtering")
    print(f"{(destination / 'patch.bin').stat().st_size} staged bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("overlay", type=Path)
    parser.add_argument("mapping", type=Path)
    parser.add_argument("output_directory", type=Path)
    args = parser.parse_args()
    generate(args.original, args.overlay, args.mapping, args.output_directory)


if __name__ == "__main__":
    main()
