"""Private to the Windows embedded runtime. Never installed into system Python."""

import ctypes
import os
import sys
from pathlib import Path

# PF_AVX_INSTRUCTIONS_AVAILABLE. The upstream x64 wheels use AVX on import.
if not ctypes.windll.kernel32.IsProcessorFeaturePresent(39):
    sys.path.insert(0, str(Path(__file__).parent / "baseline"))
    # Avoid CPU autodetection and lazy BLAS initialization inside a sketch tool
    # on Windows ARM's x64 emulator. Keep native AVX-capable PCs unchanged.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_CORETYPE", "NEHALEM")
    if "mccad.mcp" in sys.orig_argv:
        from scipy import ndimage  # noqa: F401
