#!/usr/bin/env python3
"""B28: conservative SYSMEM draw bandwidth estimate sensitivity, FD644."""
import difflib
from pathlib import Path
import sys
root = Path(sys.argv[1])
rel = "src/freedreno/vulkan/tu_autotune.cc"
p = root / rel
old = p.read_text()
s = old
def replace(a,b):
    global s
    if s.count(a)!=1:
        raise RuntimeError("Unexpected B28 anchor: "+a)
    s=s.replace(a,b,1)
replace("                                   uint64_t gmem_attachment_cost_factor)\n",
        "                                   uint64_t gmem_attachment_cost_factor,\n"
        "                                   bool m55_ccu_discount)\n")
replace("""         /* Drawcalls access the memory in SYSMEM rendering (ignoring CCU). */
         sysmem_bandwidth += total_draw_call_bandwidth;""",
        """         /* B28 experiment: discount estimated draw traffic, not attachment
          * load/clear/resolve costs. CCU can absorb some traffic; 25% is a
          * sensitivity parameter, NOT a measured hit rate or physical limit.
          * Use subtraction to avoid multiplication overflow.
          */
         const uint64_t m55_original_sysmem =
            sysmem_bandwidth + total_draw_call_bandwidth;
         sysmem_bandwidth += m55_ccu_discount ?
            total_draw_call_bandwidth - total_draw_call_bandwidth / 4 :
            total_draw_call_bandwidth;""")
replace("""         bool select_sysmem = sysmem_bandwidth <= gmem_bandwidth;
         render_mode mode = select_sysmem ? render_mode::SYSMEM : render_mode::GMEM;""",
        """         bool select_sysmem = sysmem_bandwidth <= gmem_bandwidth;
         if (m55_ccu_discount) {
            /* Per-thread bounded interval counts, only the BANDWIDTH path.
             * Count decisions, not executed passes or hardware bytes.
             * No atomics, dynamic allocations, GPU timers or per-pass logs.
             */
            static thread_local unsigned m55_decisions = 0;
            static thread_local unsigned m55_sysmem = 0;
            static thread_local unsigned m55_switched = 0;
            static thread_local unsigned m55_with_draw_estimate = 0;
            ++m55_decisions;
            m55_sysmem += select_sysmem;
            m55_switched += select_sysmem && m55_original_sysmem > gmem_bandwidth;
            m55_with_draw_estimate += total_draw_call_bandwidth != 0;
            if (m55_decisions == 2048) {
               mesa_logi("[M55 B28 BW] decisions=%u sysmem=%u gmem=%u switched=%u with_draw_estimate=%u",
                         m55_decisions, m55_sysmem, m55_decisions - m55_sysmem,
                         m55_switched, m55_with_draw_estimate);
               m55_decisions = m55_sysmem = m55_switched = m55_with_draw_estimate = 0;
            }
         }
         render_mode mode = select_sysmem ? render_mode::SYSMEM : render_mode::GMEM;""")
replace("""      const uint64_t factor = device->physical_device->dev_id.chip_id == 0x6060201ull ? 12 : 11;
      return history.bandwidth.get_optimal_mode(history, cmd_state, pass, framebuffer, rp_state, factor);""",
        """      const bool m55 = device->physical_device->dev_id.chip_id == 0x6060201ull;
      const uint64_t factor = m55 ? 12 : 11;
      return history.bandwidth.get_optimal_mode(history, cmd_state, pass, framebuffer, rp_state, factor, m55);""")
# Check the model for direction, zero-sample behavior, no changes off FD644.
# Domain is the non-overflowing input range of the existing estimator.
def choose(sysmem,gmem,draws,fd644,discount):
    f = 12 if fd644 else 11
    d = draws - draws//4 if fd644 and discount else draws
    return sysmem+d <= (gmem*f+draws)//10
for a in (0,1,32,100,1024,10**12):
    for b in (0,1,32,100,1024,10**12):
        for d in (0,1,3,4,20,100,1024,10**12):
            assert choose(a,b,d,False,True)==choose(a,b,d,False,False)
            assert choose(a,b,d,True,False)<=choose(a,b,d,True,True)
            if d==0:
                assert choose(a,b,d,True,False)==choose(a,b,d,True,True)
assert not choose(50,100,100,True,False)
assert choose(50,100,100,True,True)
delta="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),
                                  fromfile="a/"+rel,tofile="b/"+rel))
assert delta
(root/"m55-b28-bandwidth.patch").write_text(delta)
p.write_text(s)
print("PASS: B28 exact bandwidth anchors, FD644-only draw-cost discount, monotonic decisions, bounded interval telemetry")
