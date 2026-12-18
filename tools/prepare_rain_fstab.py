#!/usr/bin/env python3
"""Stage a Redmi 10C fstab that mounts a freshly formatted /data unencrypted."""

import argparse
from pathlib import Path
import re


EXPECTED_DEVICE = b"/dev/block/bootdevice/by-name/userdata"
ENCRYPTION_FLAGS = {b"fileencryption", b"metadata_encryption", b"keydirectory"}


def unencrypted_fstab(original):
    lines = original.splitlines(keepends=True)
    records = [
        index for index, line in enumerate(lines)
        if re.match(rb"^\s*/dev/block/\S+\s+/data\s+", line)
    ]
    if len(records) != 1:
        raise ValueError("expected exactly one /data record")
    index = records[0]
    parts = re.split(rb"([ \t]+)", lines[index])
    fields = [i for i, part in enumerate(parts) if part.strip()]
    if len(fields) != 5:
        raise ValueError("unexpected /data fstab columns")
    device, mount_point, fs_type, mount_options, manager_flags = fields
    if (parts[device], parts[mount_point], parts[fs_type]) != (EXPECTED_DEVICE, b"/data", b"f2fs"):
        raise ValueError("unexpected Redmi 10C /data filesystem")

    options = parts[mount_options].split(b",")
    flags = parts[manager_flags].rstrip(b"\r\n").split(b",")
    keys = {flag.partition(b"=")[0] for flag in flags}
    if not ENCRYPTION_FLAGS <= keys:
        raise ValueError("expected existing file and metadata encryption flags")
    parts[mount_options] = b",".join(option for option in options if option != b"inlinecrypt")
    ending = parts[manager_flags][len(parts[manager_flags].rstrip(b"\r\n")):]
    parts[manager_flags] = b",".join(flag for flag in flags if flag.partition(b"=")[0] not in ENCRYPTION_FLAGS) + ending
    lines[index] = b"".join(parts)
    return b"".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        changed = unencrypted_fstab(args.original.read_bytes())
        with args.output.open("xb") as file:
            file.write(changed)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
