#!/usr/bin/env python3
"""Prepare the tested Redmi 10C boot image for a dedicated iOS partition."""

import argparse
import hashlib
from pathlib import Path
import struct


SOURCE_SHA256 = "d1b27bbcc9efa0ded44ff9115ab3e2e98e2f1c3e2ce46dda309ad8e4dc66e18b"
PAGE = 4096
CMDLINE_OFFSET = 0x48
CMDLINE_SIZE = 608
SEGMENT_TABLE = CMDLINE_OFFSET + CMDLINE_SIZE
ROOT_ARGS = {
    "rd": "ufsroot0",
    "ufsroot": "iosroot",
    "ufsrw": "0",
    "rootrw": "0",
    "sweetlog": "0",
}


def cmdline_offset(image):
    if len(image) < PAGE or image[:8] != b"ANDROID!":
        raise ValueError("expected an Android boot image")
    kernel_size = struct.unpack_from("<I", image, 8)[0]
    header_size = struct.unpack_from("<I", image, 20)[0]
    version = struct.unpack_from("<I", image, 40)[0]
    signature_size = struct.unpack_from("<I", image, 1580)[0]
    if (header_size, version, signature_size) != (1584, 4, 0):
        raise ValueError("expected an unsigned Android boot v4 header")

    end = PAGE + kernel_size
    if end > len(image):
        raise ValueError("truncated Android kernel")
    payloads = [
        offset
        for offset in range(2 * PAGE, end - SEGMENT_TABLE + 1, PAGE)
        if image[offset:offset + 8] == b"SWEETXNU"
    ]
    if len(payloads) != 1:
        raise ValueError("expected one page-aligned SWEETXNU payload in the kernel")

    payload = payloads[0]
    version, segments = struct.unpack_from("<II", image, payload + 8)
    adt_offset, adt_size = struct.unpack_from("<QQ", image, payload + 0x20)
    if version != 1 or not segments or not adt_size:
        raise ValueError("invalid SWEETXNU header")
    if not SEGMENT_TABLE + 32 * segments <= adt_offset <= end - payload - adt_size:
        raise ValueError("invalid SWEETXNU segment table or device tree bounds")
    return payload + CMDLINE_OFFSET


def retarget(image, *, audio=False, speaker_test=False, writable=False):
    if speaker_test and writable:
        raise ValueError("speaker-test mode must remain read-only")
    offset = cmdline_offset(image)
    end = offset + CMDLINE_SIZE
    raw_args, terminator, padding = image[offset:end].partition(b"\0")
    if not terminator or any(padding):
        raise ValueError("invalid SWEETXNU boot argument padding")

    args = raw_args.decode("ascii").split()
    if [arg for arg in args if arg.partition("=")[0] == "rd"] != ["rd=ufsroot0"]:
        raise ValueError("expected the original ufsroot0 boot argument")

    settings = ROOT_ARGS.copy()
    if writable:
        settings.update(ufsrw="1", rootrw="1")
    if audio or speaker_test:
        settings["adsp"] = "1"
    if speaker_test:
        # Initialize the UFS driver from an existing label so ADSP can read its firmware.
        # The cust partition is read-only and has no iOS root to boot.
        settings.update(ufsroot="cust", adsp_tone="2", adsp_vol="-18")
    args = [arg for arg in args if arg.partition("=")[0] not in settings]
    args.extend(f"{key}={value}" for key, value in settings.items())
    cmdline = " ".join(args).encode("ascii")
    if len(cmdline) >= CMDLINE_SIZE:
        raise ValueError("new boot arguments do not fit in the payload")
    return image[:offset] + cmdline.ljust(CMDLINE_SIZE, b"\0") + image[end:]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="tested 1057 FT8006S byte boot image")
    parser.add_argument("output", type=Path, help="new file for the iosroot probe")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--audio", action="store_true", help="enable the existing ADSP audio path")
    mode.add_argument("--speaker-test", action="store_true", help="play a 2-second chime without an iOS root")
    parser.add_argument("--writable", action="store_true", help="permit writes to iosroot only")
    args = parser.parse_args()
    try:
        source = args.source.read_bytes()
        if hashlib.sha256(source).hexdigest() != SOURCE_SHA256:
            raise ValueError("SHA-256 does not match the tested Redmi 10C boot image")
        image = retarget(source, audio=args.audio, speaker_test=args.speaker_test, writable=args.writable)
        with args.output.open("xb") as output:
            output.write(image)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    print(f"{hashlib.sha256(image).hexdigest()}  {args.output}")


if __name__ == "__main__":
    main()
