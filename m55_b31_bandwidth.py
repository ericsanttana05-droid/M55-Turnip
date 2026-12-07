#!/usr/bin/env python3
"""B31: isolate B28 SYSMEM draw-cost sensitivity with matched telemetry."""
import difflib
from pathlib import Path
import sys
root=Path(sys.argv[1])
profile=sys.argv[2]
divisor={"ccu75-observe":4,"ccu50":2}[profile]
rel="src/freedreno/vulkan/tu_autotune.cc"
p=root/rel
old=p.read_text()
s=old
def replace(a,b):
    global s
    if s.count(a)!=1:
        raise RuntimeError("Unexpected B31 anchor: "+a)
    s=s.replace(a,b,1)
replace("          * load/clear/resolve costs. CCU can absorb some traffic; 25% is a\n",
        "          * load/clear/resolve costs. B31 uses a fixed experimental discount, a\n")
replace("            total_draw_call_bandwidth - total_draw_call_bandwidth / 4 :",
        "            total_draw_call_bandwidth - total_draw_call_bandwidth / "+str(divisor)+" :")
replace("            static thread_local unsigned m55_with_draw_estimate = 0;",
        """            static thread_local unsigned m55_with_draw_estimate = 0;
            static thread_local unsigned m55_vs_b28 = 0;
            static thread_local bool m55_first_interval = true;""")
replace("""            m55_with_draw_estimate += total_draw_call_bandwidth != 0;
            if (m55_decisions == 2048) {
               mesa_logi("[M55 B28 BW] decisions=%u sysmem=%u gmem=%u switched=%u with_draw_estimate=%u",
                         m55_decisions, m55_sysmem, m55_decisions - m55_sysmem,
                         m55_switched, m55_with_draw_estimate);
               m55_decisions = m55_sysmem = m55_switched = m55_with_draw_estimate = 0;
            }""",
        """            m55_with_draw_estimate += total_draw_call_bandwidth != 0;
            const uint64_t m55_b28_sysmem =
               m55_original_sysmem - total_draw_call_bandwidth / 4;
            m55_vs_b28 += select_sysmem != (m55_b28_sysmem <= gmem_bandwidth);
            if (m55_decisions == (m55_first_interval ? 128u : 2048u)) {
               mesa_logi("[M55 B31 BW] profile="""+profile+""" decisions=%u sysmem=%u gmem=%u switched_vs_b25=%u switched_vs_b28=%u with_draw_estimate=%u",
                         m55_decisions, m55_sysmem, m55_decisions - m55_sysmem,
                         m55_switched, m55_vs_b28, m55_with_draw_estimate);
               m55_decisions = m55_sysmem = m55_switched = m55_with_draw_estimate = m55_vs_b28 = 0;
               m55_first_interval = false;
            }""")
# Verify same-input behavior in the existing model's non-overflowing domain.
# Neither profile alters forced modes, attachment costs, or GMEM terms.
def choose(a,b,d,chip,div):
    f=12 if chip else 11
    original=a+d
    adjusted=original-d//div if chip else original
    return adjusted <= (b*f+d)//10
for a in (0,1,20,50,100,1024,10**12):
    for b in (0,1,20,50,100,1024,10**12):
        for d in (0,1,3,4,20,100,1024,10**12):
            assert choose(a,b,d,False,2)==choose(a,b,d,False,4)
            assert choose(a,b,d,True,4)<=choose(a,b,d,True,2)
            if d==0:
                assert choose(a,b,d,True,4)==choose(a,b,d,True,2)
assert not choose(80,100,100,True,4)
assert choose(80,100,100,True,2)
delta="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),
                                  fromfile="a/"+rel,tofile="b/"+rel))
assert delta
(root/"m55-b31-bandwidth.patch").write_text(delta)
p.write_text(s)
print("PASS: B31 exact B28 anchors; matched telemetry; FD644 draw-cost divisor",divisor)
