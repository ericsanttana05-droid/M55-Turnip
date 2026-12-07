#!/usr/bin/env python3
"""B23: isolate the GMEM attachment-cost factor of the BANDWIDTH autotuner."""
import difflib
from pathlib import Path
import sys

root = Path(sys.argv[1])
profile = sys.argv[2]
factor = {"gmem10": 10, "gmem12": 12}[profile]
rel = "src/freedreno/vulkan/tu_autotune.cc"
p = root / rel
before = p.read_text()
s = before

def replace(old, new):
    global s
    if s.count(old) != 1:
        raise RuntimeError("Unexpected B23 anchor: " + old)
    s = s.replace(old, new, 1)

# All other hardware and other algorithms retain the existing model.
# No change to the bandwidth metric, histories, render-pass eligibility,
# cache handling, tile layout, register programming or GPU timestamps.
replace("                                   const struct tu_render_pass_state *rp_state)\n      {\n         uint32_t pass_pixel_count = 0;",
        "                                   const struct tu_render_pass_state *rp_state,\n                                   uint64_t gmem_attachment_cost_factor)\n      {\n         uint32_t pass_pixel_count = 0;")
replace("         gmem_bandwidth = (gmem_bandwidth * 11 + total_draw_call_bandwidth) / 10;",
        "         gmem_bandwidth = (gmem_bandwidth * gmem_attachment_cost_factor + total_draw_call_bandwidth) / 10;")
replace("   if (config.is_enabled(algorithm::BANDWIDTH))\n      return history.bandwidth.get_optimal_mode(history, cmd_state, pass, framebuffer, rp_state);",
        """   if (config.is_enabled(algorithm::BANDWIDTH)) {
      const uint64_t factor = device->physical_device->dev_id.chip_id == 0x6060201ull ? """ + str(factor) + """ : 11;
      return history.bandwidth.get_optimal_mode(history, cmd_state, pass, framebuffer, rp_state, factor);
   }""")
assert s.count("gmem_attachment_cost_factor") == 2
assert s.count("dev_id.chip_id == 0x6060201ull") == 1
# The model is unchanged for factor 11; the variants can only move this
# particular bandwidth comparison monotonically in the intended direction.
def sysmem_selected(sys, gmem, draws, f):
    return sys + draws <= (gmem * f + draws) // 10
for gmem in (0, 1, 1024, 1000000):
    for sysmem in (0, 1, 1024, 1000000):
        for draws in (0, 1, 1024, 1000000):
            a,b,c = (sysmem_selected(sysmem,gmem,draws,k) for k in (10,11,12))
            assert a <= b <= c
            assert b == (sysmem+draws <= (gmem*11+draws)//10)
assert sysmem_selected(105,100,0,11)
assert not sysmem_selected(105,100,0,10)
assert not sysmem_selected(115,100,0,11)
assert sysmem_selected(115,100,0,12)
delta = "".join(difflib.unified_diff(before.splitlines(True),s.splitlines(True),
                                    fromfile="a/"+rel,tofile="b/"+rel))
assert delta
(root/"m55-b23-policy.patch").write_text(delta)
p.write_text(s)
print("PASS: B23 exact anchors, A644-only factor",factor,", monotonic bandwidth decision; device performance unverified")
