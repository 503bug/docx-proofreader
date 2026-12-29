#!/usr/bin/env python3
"""Check a Windows PE executable's Subsystem field using only the stdlib."""

import argparse
import struct
import sys
from pathlib import Path

IMAGE_SUBSYSTEM_WINDOWS_GUI = 2
IMAGE_SUBSYSTEM_WINDOWS_CUI = 3
DOS_HEADER_SIZE = 64
PE_SIGNATURE = b"PE\0\0"


class PEFormatError(ValueError):
    """Raised when a file is missing the expected PE structures."""


def ascii_safe(value):
    """Return text that can always be written to an ASCII-compatible console."""
    return str(value).encode("ascii", errors="backslashreplace").decode("ascii")


def read_subsystem(path):
    """Read and return the Subsystem value from a PE file."""
    try:
        with Path(path).open("rb") as executable:
            dos_header = executable.read(DOS_HEADER_SIZE)
            if len(dos_header) < DOS_HEADER_SIZE or dos_header[:2] != b"MZ":
                raise PEFormatError("missing or invalid DOS MZ header")

            pe_offset = struct.unpack_from("<I", dos_header, 0x3C)[0]
            executable.seek(pe_offset)
            if executable.read(4) != PE_SIGNATURE:
                raise PEFormatError("missing or invalid PE signature")

            coff_header = executable.read(20)
            if len(coff_header) != 20:
                raise PEFormatError("truncated COFF header")
            optional_header_size = struct.unpack_from("<H", coff_header, 16)[0]
            if optional_header_size < 70:
                raise PEFormatError("optional header is too short to contain Subsystem")

            optional_header = executable.read(optional_header_size)
            if len(optional_header) != optional_header_size:
                raise PEFormatError("truncated optional header")
            magic = struct.unpack_from("<H", optional_header, 0)[0]
            if magic not in (0x10B, 0x20B):
                raise PEFormatError("unsupported PE optional-header magic")
            return struct.unpack_from("<H", optional_header, 68)[0]
    except OSError as exc:
        raise PEFormatError(str(exc))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", help="path to the PE executable to inspect")
    args = parser.parse_args(argv)

    try:
        subsystem = read_subsystem(args.executable)
    except (PEFormatError, struct.error) as exc:
        print("ERROR: {}: {}".format(
            ascii_safe(args.executable), ascii_safe(exc)), file=sys.stderr)
        return 1

    if subsystem != IMAGE_SUBSYSTEM_WINDOWS_GUI:
        label = " (WINDOWS_CUI/console)" if subsystem == IMAGE_SUBSYSTEM_WINDOWS_CUI else ""
        print("ERROR: {} has Subsystem={}{}; expected 2 (WINDOWS_GUI)".format(
            ascii_safe(args.executable), subsystem, label), file=sys.stderr)
        return 1

    print("OK: {} has Subsystem=2 (WINDOWS_GUI; no console window)".format(
        ascii_safe(args.executable)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
