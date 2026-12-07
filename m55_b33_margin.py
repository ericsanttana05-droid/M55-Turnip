#!/usr/bin/env python3
"""B33: isolate margin-sensitive SYSMEM decisions on B32 CCU25."""
import difflib
from pathlib import Path
import sys
root=Path(sys.argv[1])
profile=sys.argv[2]
guard={"ccu25-control":False,"ccu-margin":True}[profile]
rel="src/freedreno/vulkan/tu_autotune.cc"
p=root/rel
old=p.read_text()
s=old
def replace(a,b):
    global s
    if s.count(a)!=1:
        raise RuntimeError("Unexpected B33 anchor: "+a)
    s=s.replace(a,b,1)
# Keep the B32 CCU25 model; apply the margin gate after both costs exist.
replace("""         bool select_sysmem = sysmem_bandwidth <= gmem_bandwidth;
         if (m55_ccu_discount) {""",
        """         bool select_sysmem = sysmem_bandwidth <= gmem_bandwidth;
         // The only eligible changes are B32 CCU25 wins that CCU50 would
         // classify as GMEM on these identical inputs. No forced mode changes.
         constexpr bool m55_margin_guard = """+str(guard).lower()+""";
         bool m55_margin_candidate = false;
         bool m55_margin_low = false;
         if (m55_ccu_discount && select_sysmem) {
            const uint64_t base50 = m55_original_sysmem - m55_d / 2;
            m55_margin_candidate = base50 > gmem_bandwidth;
            if (m55_margin_candidate) {
               const uint64_t min_gain = gmem_bandwidth / 32;
               // A strict win by at least max(1, floor(GMEM/32)).
               // Subtraction is safe because select_sysmem is true.
               m55_margin_low = gmem_bandwidth - sysmem_bandwidth <
                                (min_gain ? min_gain : 1);
               if (m55_margin_guard && m55_margin_low) {
                  select_sysmem = false;
                  // Keep diagnostic cost and the selected cost tier consistent.
                  sysmem_bandwidth = base50;
                  m55_cost_percent = 50;
               }
            }
         }
         if (m55_ccu_discount) {""")
replace("            static thread_local unsigned m55_density_unknown = 0;",
        """            static thread_local unsigned m55_density_unknown = 0;
            static thread_local unsigned m55_margin_candidates = 0, m55_margin_low_count = 0;
            static thread_local unsigned m55_margin_rejected = 0;""")
replace("            m55_density_unknown += !pass_pixel_count || !mean_samples || !m55_d;",
        """            m55_density_unknown += !pass_pixel_count || !mean_samples || !m55_d;
            m55_margin_candidates += m55_margin_candidate;
            m55_margin_low_count += m55_margin_low;
            m55_margin_rejected += m55_margin_guard && m55_margin_low;""")
replace('[M55 B32 BW] profile=ccu25','[M55 B33 BW] profile='+profile)
replace('to_gmem_vs50=%u density_unknown=%u",','to_gmem_vs50=%u density_unknown=%u margin_candidates=%u margin_low=%u margin_rejected=%u",')
replace('m55_to_sysmem_vs50, m55_to_gmem_vs50, m55_density_unknown);',
        'm55_to_sysmem_vs50, m55_to_gmem_vs50, m55_density_unknown,\n                         m55_margin_candidates, m55_margin_low_count, m55_margin_rejected);')
replace('               m55_to_sysmem_vs50 = m55_to_gmem_vs50 = m55_density_unknown = 0;',
        '               m55_to_sysmem_vs50 = m55_to_gmem_vs50 = m55_density_unknown = 0;\n               m55_margin_candidates = m55_margin_low_count = m55_margin_rejected = 0;')
# Mirror the decision function, test exact equality, direction and thresholds.
# Domain: the existing non-overflowing B32 bandwidth estimator.
def select(a,g,d,fd644,guard):
    s25=a+(d+3)//4
    s50=a+d-d//2
    chosen=(s25 if fd644 else a+d)<=g
    candidate=fd644 and chosen and s50>g
    low=candidate and g-s25<max(1,g//32)
    return chosen and not (guard and low),candidate,low
for a in (0,1,15,20,50,100,1024,10**12):
    for g in (0,1,16,32,50,100,1024,10**12):
        for d in (0,1,2,3,4,20,100,1024,10**12):
            control,candidate,low=select(a,g,d,True,False)
            guarded,candidate2,low2=select(a,g,d,True,True)
            base50=a+d-d//2<=g
            assert control==(a+(d+3)//4<=g)
            assert base50<=guarded<=control
            assert (candidate,low)==(candidate2,low2)
            assert low<=candidate
            assert (control!=guarded)==low
            assert select(a,g,d,False,True)==select(a,g,d,False,False)
assert select(75,100,100,True,False)==(True,True,True)
assert select(75,100,100,True,True)==(False,True,True)
assert select(72,100,100,True,True)==(True,True,False)
assert select(73,100,100,True,True)==(False,True,True)
assert select(50,100,100,True,True)==(True,False,False)
delta="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),
                                  fromfile="a/"+rel,tofile="b/"+rel))
assert delta
(root/"m55-b33-margin.patch").write_text(delta)
p.write_text(s)
print("PASS: B33 exact B32 CCU25 anchors, margin boundaries, control equality, bounded direction, off-FD644 unchanged:",profile)
