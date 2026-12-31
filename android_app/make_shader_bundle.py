"""Write the visualizer's shaders translated to GLSL ES, for the APK (build.sh):

    .venv/bin/python android_app/make_shader_bundle.py <out.zip>

Needs what PuiKit compiles shaders with: brew install glslang spirv-cross.
"""

import os
import sys

out = os.path.abspath(sys.argv[1])
os.environ["PUIKIT_SHADER_BUNDLE_RECORD"] = out      # record what is compiled from here on

from puikit import shaderc  # noqa: E402
from puikit.gpu.graph import compile_stages  # noqa: E402

from phonolite.scenes import SCENES  # noqa: E402

if shaderc.missing() is not None:
    sys.exit(shaderc.missing())
for make, _ in SCENES.values():
    compile_stages(make())
del os.environ["PUIKIT_SHADER_BUNDLE_RECORD"]        # or it is written again at exit, for every target
print(f"shaders: {shaderc.write_bundle(out, merge=False, targets=('essl',))} stages")
