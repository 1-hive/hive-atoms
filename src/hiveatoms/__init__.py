# SPDX-License-Identifier: GPL-3.0-or-later
"""hive-atoms: the hive record as MeTTa atoms (One Hive R3). See SPEC-atoms.md."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("hiveatoms")
except PackageNotFoundError:  # a source tree that is not installed
    __version__ = "0+unknown"
