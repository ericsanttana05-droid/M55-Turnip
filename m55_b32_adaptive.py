#!/usr/bin/env python3
"""B32: fixed 50/25 and sample-density adaptive SYSMEM estimate."""
import difflib
from pathlib import Path
import sys
root=Path(sys.argv[1])
profile=sys.argv[2]
kind={"ccu50-control":0,"ccu25":1,"ccu-adaptive":2}[profile]
rel="src/freedreno/vulkan/tu_autotune.cc"
p=root/rel
old=p.read_text()
s=old
def replace(a,b):
    global s
    if s.count(a)!=1:
        raise RuntimeError("Unexpected B32 anchor: "+a)
    s=s.replace(a,b,1)
replace("""         sysmem_bandwidth += m55_ccu_discount ?
            total_draw_call_bandwidth - total_draw_call_bandwidth / 2 :
            total_draw_call_bandwidth;""",
        """         // Fixed build profile. Only FD644 BANDWIDTH decisions change.
         // Sample density is a proxy, not measured overdraw or cache hit rate.
         constexpr unsigned m55_profile = """+str(kind)+""";
         unsigned m55_cost_percent = 50;
         if (m55_profile == 1) {
            m55_cost_percent = 25;
         } else if (m55_profile == 2 && pass_pixel_count &&
                    mean_samples && total_draw_call_bandwidth) {
            if (mean_samples <= uint64_t(pass_pixel_count))
               m55_cost_percent = 25;
            else if (mean_samples >= uint64_t(pass_pixel_count) * 4)
               m55_cost_percent = 75;
         }
         const uint64_t m55_d = total_draw_call_bandwidth;
         // Round remaining cost upward, without multiplying a 64-bit estimate.
         const uint64_t m55_draw_cost =
            m55_cost_percent == 25 ? m55_d / 4 + (m55_d % 4 != 0) :
            m55_cost_percent == 75 ? m55_d - m55_d / 4 :
                                     m55_d - m55_d / 2;
         sysmem_bandwidth += m55_ccu_discount ? m55_draw_cost : m55_d;""")
replace("            static thread_local bool m55_first_interval = true;",
        """            static thread_local bool m55_first_interval = true;
            static thread_local unsigned m55_cost25 = 0, m55_cost50 = 0, m55_cost75 = 0;
            static thread_local unsigned m55_to_sysmem_vs50 = 0, m55_to_gmem_vs50 = 0;
            static thread_local unsigned m55_density_unknown = 0;""")
replace("""            if (m55_decisions == (m55_first_interval ? 128u : 2048u)) {
               mesa_logi("[M55 B31 BW] profile=ccu50 decisions=%u sysmem=%u gmem=%u switched_vs_b25=%u switched_vs_b28=%u with_draw_estimate=%u",
                         m55_decisions, m55_sysmem, m55_decisions - m55_sysmem,
                         m55_switched, m55_vs_b28, m55_with_draw_estimate);
               m55_decisions = m55_sysmem = m55_switched = m55_with_draw_estimate = m55_vs_b28 = 0;
               m55_first_interval = false;
            }""",
        """            m55_cost25 += m55_cost_percent == 25;
            m55_cost50 += m55_cost_percent == 50;
            m55_cost75 += m55_cost_percent == 75;
            m55_density_unknown += !pass_pixel_count || !mean_samples || !m55_d;
            const bool m55_base50_sysmem =
               m55_original_sysmem - m55_d / 2 <= gmem_bandwidth;
            m55_to_sysmem_vs50 += select_sysmem && !m55_base50_sysmem;
            m55_to_gmem_vs50 += !select_sysmem && m55_base50_sysmem;
            if (m55_decisions == (m55_first_interval ? 128u : 2048u)) {
               mesa_logi("[M55 B32 BW] profile="""+profile+""" decisions=%u sysmem=%u gmem=%u switched_vs_b25=%u switched_vs_b28=%u with_draw_estimate=%u cost25=%u cost50=%u cost75=%u to_sysmem_vs50=%u to_gmem_vs50=%u density_unknown=%u",
                         m55_decisions, m55_sysmem, m55_decisions - m55_sysmem,
                         m55_switched, m55_vs_b28, m55_with_draw_estimate,
                         m55_cost25, m55_cost50, m55_cost75,
                         m55_to_sysmem_vs50, m55_to_gmem_vs50, m55_density_unknown);
               m55_decisions = m55_sysmem = m55_switched = m55_with_draw_estimate = m55_vs_b28 = 0;
               m55_cost25 = m55_cost50 = m55_cost75 = 0;
               m55_to_sysmem_vs50 = m55_to_gmem_vs50 = m55_density_unknown = 0;
               m55_first_interval = false;
            }""")
def percent(kind,pixels,samples,d):
    if kind==1:return 25
    if kind==2 and pixels and samples and d:
        if samples<=pixels:return 25
        if samples>=4*pixels:return 75
    return 50
def cost(d,p):
    return d//4+bool(d%4) if p==25 else d-d//4 if p==75 else d-d//2
def select(a,b,d,chip,p):
    return a+(cost(d,p) if chip else d)<=(b*(12 if chip else 11)+d)//10
for d in (0,1,2,3,4,5,99,100,1024,2**64-1):
    assert cost(d,25)==(d+3)//4
    assert cost(d,50)==d-d//2
    assert cost(d,75)==(3*d+3)//4
    assert cost(d,25)<=cost(d,50)<=cost(d,75)<=d
for pixels in (1,100,2**32-1):
    assert percent(2,pixels,0,100)==50
    assert percent(2,pixels,pixels,100)==25
    assert percent(2,pixels,pixels+1,100)==50
    assert percent(2,pixels,4*pixels-1,100)==50
    assert percent(2,pixels,4*pixels,100)==75
assert percent(2,0,100,100)==50
assert percent(2,100,100,0)==50
for a in (0,1,20,50,100,1024,10**12):
    for b in (0,1,20,50,100,1024,10**12):
        for d in (0,1,3,4,20,100,1024,10**12):
            assert select(a,b,d,True,75)<=select(a,b,d,True,50)<=select(a,b,d,True,25)
            assert select(a,b,d,True,50)==(a+d-d//2<=(b*12+d)//10)
            assert select(a,b,d,False,25)==select(a,b,d,False,75)
delta="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),
                                  fromfile="a/"+rel,tofile="b/"+rel))
assert delta
(root/"m55-b32-adaptive.patch").write_text(delta)
p.write_text(s)
print("PASS: B32 exact B31 anchors, density boundaries, rounding, monotonic fixed costs, control equality, off-FD644 unchanged:",profile)
