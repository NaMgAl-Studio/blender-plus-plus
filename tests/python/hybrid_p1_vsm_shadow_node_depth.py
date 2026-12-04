"""Actual native VSM Ray Depth conformance with isolated shadow-domain controls.
The original unmasked99/102 oracle is preserved byte-for-byte in validation and
source freeze101; it changed CAMERA coverage and was independently refuted105.
No old rendering check is removed: the corrected conformance adds all64/all256
camera-SSS invariance and original native Source controls, then exact full Film.
"""
from pathlib import Path
import runpy
import sys

if '--socket' not in sys.argv:
    sys.argv.extend(['--socket', 'Ray Depth'])
if '--effect' not in sys.argv:
    sys.argv.extend(['--effect', 'transparency'])
runpy.run_path(str(Path(__file__).with_name('hybrid_p1_vsm_shadow_node_context.py')),
              run_name='__main__')
