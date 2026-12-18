#!/usr/bin/env python3
"""Stage Redmi 10C GPT copies with a separate 24 GiB HFS+ iosroot."""

import argparse
import hashlib
from pathlib import Path
import struct
import uuid
import zlib


BLOCK = 4096
DISK_BLOCKS = 29_644_800
IOS_BLOCKS = 24 * 1024**3 // BLOCK
ALIGNMENT = 1024**2 // BLOCK
PRIMARY_BLOCKS = 6
BACKUP_START = DISK_BLOCKS - 5
FIRST_USABLE = 6
LAST_USABLE = BACKUP_START - 1
ENTRY_SIZE = 128
ENTRY_COUNT = 32
USERDATA_FIRST = 22_700_352 // 8
ORIGINAL_HASHES = (
    "c3067edb4aaa92e266027f6b4ddce53b555b482aea24d7d89645d6764914c2be",
    "64e6ea8396467ffb86c14eda4a7ace6eff70bcc9d55543aeae07f64138c7c6a2",
)
HFS_TYPE = uuid.UUID("48465300-0000-11aa-aa11-00306543ecac")


def read_table(copy, base, header_lba, other_lba):
    header = (header_lba - base) * BLOCK
    if copy[header:header + 8] != b"EFI PART":
        raise ValueError("invalid GPT magic")
    header_size, header_crc = struct.unpack_from("<II", copy, header + 12)
    if not 92 <= header_size <= BLOCK:
        raise ValueError("invalid GPT header size")
    header_bytes = bytearray(copy[header:header + header_size])
    struct.pack_into("<I", header_bytes, 16, 0)
    if zlib.crc32(header_bytes) != header_crc:
        raise ValueError("invalid GPT header CRC")
    layout = struct.unpack_from("<4Q", copy, header + 24)
    if layout != (header_lba, other_lba, FIRST_USABLE, LAST_USABLE):
        raise ValueError("unexpected GPT disk bounds")
    table_lba, count, entry_size, table_crc = struct.unpack_from("<QIII", copy, header + 72)
    if (count, entry_size) != (ENTRY_COUNT, ENTRY_SIZE):
        raise ValueError("unexpected GPT table shape")
    offset = (table_lba - base) * BLOCK
    end = offset + count * entry_size
    if not 0 <= offset < end <= len(copy) or offset <= header < end:
        raise ValueError("GPT entries outside their table area")
    entries = copy[offset:end]
    if zlib.crc32(entries) != table_crc:
        raise ValueError("invalid GPT entry array CRC")
    return header, offset, entries


def with_table(copy, header, offset, entries):
    result = bytearray(copy)
    result[offset:offset + len(entries)] = entries
    struct.pack_into("<I", result, header + 88, zlib.crc32(entries))
    struct.pack_into("<I", result, header + 16, 0)
    header_size = struct.unpack_from("<I", result, header + 12)[0]
    struct.pack_into("<I", result, header + 16, zlib.crc32(result[header:header + header_size]))
    return bytes(result)


def partition_plan(primary, backup):
    if (len(primary), len(backup)) != (PRIMARY_BLOCKS * BLOCK, 5 * BLOCK):
        raise ValueError("unexpected GPT copy lengths")
    ph, po, table = read_table(primary, 0, 1, DISK_BLOCKS - 1)
    bh, bo, mirror = read_table(backup, BACKUP_START, DISK_BLOCKS - 1, 1)
    if table != mirror or primary[ph + 56:ph + 72] != backup[bh + 56:bh + 72]:
        raise ValueError("GPT copies disagree")

    userdata = 15 * ENTRY_SIZE
    new_slot = userdata + ENTRY_SIZE
    userdata_name = table[userdata + 56:new_slot].decode("utf-16-le").rstrip("\0")
    previous_bounds = struct.unpack_from("<QQ", table, userdata + 32)
    if userdata_name != "userdata" or previous_bounds != (USERDATA_FIRST, LAST_USABLE):
        raise ValueError("unexpected userdata layout")
    if any(table[new_slot:]):
        raise ValueError("unexpected occupied partition entries after userdata")

    ios_first = (LAST_USABLE + 1 - IOS_BLOCKS) // ALIGNMENT * ALIGNMENT
    if ios_first <= USERDATA_FIRST:
        raise ValueError("new partition overlaps the start of userdata")
    entries = bytearray(table)
    struct.pack_into("<Q", entries, userdata + 40, ios_first - 1)
    entry = struct.pack("<16s16sQQQ72s", HFS_TYPE.bytes_le, uuid.uuid4().bytes_le,
                        ios_first, LAST_USABLE, 0, "iosroot".encode("utf-16-le"))
    entries[new_slot:new_slot + ENTRY_SIZE] = entry
    return with_table(primary, ph, po, entries), with_table(backup, bh, bo, entries), ios_first


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original_primary", type=Path)
    parser.add_argument("original_backup", type=Path)
    parser.add_argument("output_directory", type=Path)
    args = parser.parse_args()
    try:
        originals = (args.original_primary.read_bytes(), args.original_backup.read_bytes())
        if tuple(hashlib.sha256(data).hexdigest() for data in originals) != ORIGINAL_HASHES:
            raise ValueError("GPT files do not match the recorded Redmi 10C originals")
        primary, backup, ios_first = partition_plan(*originals)
        args.output_directory.mkdir()
        for name, copy in (("primary.bin", primary), ("backup.bin", backup)):
            path = args.output_directory / name
            with path.open("xb") as file:
                file.write(copy)
            print(f"{hashlib.sha256(copy).hexdigest()}  {path}")
        print(f"userdata: {USERDATA_FIRST}..{ios_first - 1}")
        print(f"iosroot: {ios_first}..{LAST_USABLE}")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
