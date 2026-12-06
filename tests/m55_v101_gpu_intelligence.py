#!/usr/bin/env python3
"""V10.1 passive GPU submission attribution and pacing diagnostics."""
from pathlib import Path
import subprocess
import tempfile
import sys
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def replace(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("Unexpected V10.1 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
# No extra GPU queries or waits. Per-submission work composition rather
# than artificial per-pass barriers or forced GPU profiling flushes.
helper=r"""
static _Atomic bool m55_gpu_detail;
static _Atomic uint64_t m55_gpu_resolves,m55_gpu_positive,m55_gpu_credit;
static uint64_t m55_gpu_passes,m55_gpu_dispatches; // render thread only
static unsigned m55_gpu_kind(uint64_t passes,uint64_t dispatches) {
    return (passes ? 1u : 0u) | (dispatches ? 2u : 0u);
}
static unsigned m55_gpu_zero_kind(uint64_t prev,uint64_t curr,
                                  uint64_t prev_positive,uint64_t curr_positive) {
    if(curr==prev) return 0; // no resolve observed
    if(curr_positive==prev_positive) return 1; // no positive raw span observed
    return 2; // positive raw span observed, no newly credited time
}
static bool m55_gpu_on(void) {
    return atomic_load_explicit(&m55_gpu_detail,memory_order_relaxed);
}
"""
replace("static _Atomic bool m55_sync_detail;","static _Atomic bool m55_sync_detail;\n"+helper)
replace("       H_SW_D0,H_SW_D1_4,H_SW_D5P,H_SW_UNKNOWN,H_SW_NS0,H_SW_NS1_4,H_SW_NS5P,H_SW_NSUNKNOWN,H_COUNT };",
        """       H_SW_D0,H_SW_D1_4,H_SW_D5P,H_SW_UNKNOWN,H_SW_NS0,H_SW_NS1_4,H_SW_NS5P,H_SW_NSUNKNOWN,
       H_GPU_ZERO_NORES,H_GPU_ZERO_NOPOS,H_GPU_ZERO_POS,H_GPU_FIRST,H_GPU_HITCH,
       H_GPU_RAW_NS,H_GPU_CREDIT_NS,H_GPU_OVERLAP_NS,H_GPU_RAW_ZERO,H_GPU_RAW_REVERSE,H_GPU_ROUND_ZERO,
       H_GPU_OTHER,H_GPU_GRAPHICS,H_GPU_COMPUTE,H_GPU_MIXED,
       H_GPU_OTHER_NS,H_GPU_GRAPHICS_NS,H_GPU_COMPUTE_NS,H_GPU_MIXED_NS,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on()) {
        LOG("[M55 HORIZON PACE ZERO] no_resolve %llu no_positive %llu positive_no_credit %llu first %llu hitch %llu\n",
            H(H_GPU_ZERO_NORES),H(H_GPU_ZERO_NOPOS),H(H_GPU_ZERO_POS),H(H_GPU_FIRST),H(H_GPU_HITCH));
        LOG("[M55 HORIZON GPU SPAN] raw_ns %llu credited_ns %llu overlap_ns %llu equal_ticks %llu reversed_ticks %llu rounded_zero %llu\n",
            H(H_GPU_RAW_NS),H(H_GPU_CREDIT_NS),H(H_GPU_OVERLAP_NS),H(H_GPU_RAW_ZERO),H(H_GPU_RAW_REVERSE),H(H_GPU_ROUND_ZERO));
        LOG("[M55 HORIZON GPU WORK] other %llu graphics %llu compute %llu mixed %llu other_ns %llu graphics_ns %llu compute_ns %llu mixed_ns %llu\n",
            H(H_GPU_OTHER),H(H_GPU_GRAPHICS),H(H_GPU_COMPUTE),H(H_GPU_MIXED),
            H(H_GPU_OTHER_NS),H(H_GPU_GRAPHICS_NS),H(H_GPU_COMPUTE_NS),H(H_GPU_MIXED_NS));
    }
#undef H
}""")
replace("    bool presentation;\n#endif\n} CounterQ;",
        "    bool presentation;\n    uint64_t m55_passes,m55_dispatches;\n#endif\n} CounterQ;")
replace("    if (first || p > 100000000ull) return;  // (loading, a hitch: not a pace)",
        """#ifdef __ANDROID__
    if(m55_gpu_on() && (first || p>100000000ull))
        m55_render_add(first ? H_GPU_FIRST : H_GPU_HITCH,1);
#endif
    if (first || p > 100000000ull) return;  // (loading, a hitch: not a pace)""")
replace("        if(m55_render_on()) m55_render_add(gpu ? H_Q_PACE_VALID : H_Q_PACE_ZERO,1);",
        """        if(m55_render_on()) m55_render_add(gpu ? H_Q_PACE_VALID : H_Q_PACE_ZERO,1);
        if(m55_gpu_on()) {
            // Independent cumulative atomics: a concurrent resolver can
            // cross this sampling boundary. Diagnostic only, not policy.
            static uint64_t prev_resolves,prev_positive;
            uint64_t resolved=atomic_load_explicit(&m55_gpu_resolves,memory_order_acquire);
            uint64_t positive=atomic_load_explicit(&m55_gpu_positive,memory_order_relaxed);
            if(!gpu) m55_render_add(H_GPU_ZERO_NORES+
                m55_gpu_zero_kind(prev_resolves,resolved,prev_positive,positive),1);
            prev_resolves=resolved;prev_positive=positive;
        }""")
replace("            if (s1 > s0) {",
        """            if(m55_gpu_on()) {
                if(se[1]==se[0]) m55_render_add(H_GPU_RAW_ZERO,1);
                else if(se[1]<se[0]) m55_render_add(H_GPU_RAW_REVERSE,1);
                else {
                    atomic_fetch_add_explicit(&m55_gpu_positive,1,memory_order_relaxed);
                    if(s1<=s0) m55_render_add(H_GPU_ROUND_ZERO,1);
                }
            }
            if (s1 > s0) {""")
replace("                gpu_busy_total += ns;\n                if(m55_render_on()) m55_render_add(H_Q_BUSY_NS,ns);",
r"""                gpu_busy_total += ns;
                if(m55_render_on()) m55_render_add(H_Q_BUSY_NS,ns);
                if(m55_gpu_on()) {
                    uint64_t raw=(uint64_t)(s1-s0);
                    unsigned kind=m55_gpu_kind(q->m55_passes,q->m55_dispatches);
                    m55_render_add(H_GPU_RAW_NS,raw);
                    m55_render_add(H_GPU_CREDIT_NS,ns);
                    m55_render_add(H_GPU_OVERLAP_NS,raw-ns);
                    m55_render_add(H_GPU_OTHER+kind,1);
                    m55_render_add(H_GPU_OTHER_NS+kind,ns);
                    if(ns) atomic_fetch_add_explicit(&m55_gpu_credit,1,memory_order_relaxed);
                    // Bounded samples keyed by actual submission sequence.
                    if(!(q->seq&63u))
                        LOG("[M55 GPU SUB SAMPLE] seq %llu passes %llu dispatches %llu present %u raw_ns %llu credit_ns %llu\n",
                            (unsigned long long)q->seq,(unsigned long long)q->m55_passes,
                            (unsigned long long)q->m55_dispatches,(unsigned)q->presentation,
                            (unsigned long long)raw,(unsigned long long)ns);
                }""")
replace("        } else vk_timing_trace_query_failure(result, 0, q->seq);",
        """        } else vk_timing_trace_query_failure(result, 0, q->seq);
        if(m55_gpu_on()) atomic_fetch_add_explicit(&m55_gpu_resolves,1,memory_order_release);""")
replace("        cq[cur_sub].presentation = wait != VK_NULL_HANDLE || signal != VK_NULL_HANDLE;",
        """        cq[cur_sub].presentation = wait != VK_NULL_HANDLE || signal != VK_NULL_HANDLE;
        cq[cur_sub].m55_passes=m55_gpu_passes;
        cq[cur_sub].m55_dispatches=m55_gpu_dispatches;""")
replace("    cur_sub = (int)m55_sub_next((unsigned)cur_sub,m55_sub_slots);",
        """    cur_sub = (int)m55_sub_next((unsigned)cur_sub,m55_sub_slots);
    m55_gpu_passes=m55_gpu_dispatches=0;""")
replace("    stat_passes++;",
        """    stat_passes++;
#ifdef __ANDROID__
    if(m55_gpu_on()) ++m55_gpu_passes;
#endif""")
if s.count("stat_dispatches++;")!=2: raise RuntimeError("V10.1 dispatch anchors")
s=s.replace("stat_dispatches++;","""stat_dispatches++;
#ifdef __ANDROID__
    if(m55_gpu_on()) ++m55_gpu_dispatches;
#endif""")
replace("        m55_render_add(H_SW_NS0+hs_bin,SDL_GetTicksNS()-hs_start);",
r"""        uint64_t hs_elapsed=SDL_GetTicksNS()-hs_start;
        m55_render_add(H_SW_NS0+hs_bin,hs_elapsed);
        uint64_t target=seq>s ? s : seq;
        if(m55_gpu_on() && target && !(target&63u))
            LOG("[M55 GPU WAIT SAMPLE] seq %llu requested %llu submitted %llu bin %u ns %llu\n",
                (unsigned long long)target,(unsigned long long)seq,
                (unsigned long long)s,hs_bin,(unsigned long long)hs_elapsed);""")
# Mode 16 matches mode 15 with added passive telemetry; mode 15 unchanged.
replace('    if(!strcmp(diag,"12") || !strcmp(diag,"14") || !strcmp(diag,"15")) return 512;',
        '    if(!strcmp(diag,"12") || !strcmp(diag,"14") || !strcmp(diag,"15") || !strcmp(diag,"16")) return 512;')
old='diag && ('+' || '.join('!strcmp(diag, "%d")'%i for i in range(1,16))+')'
new=old[:-1]+' || !strcmp(diag, "16"))'
if s.count(old)!=2: raise RuntimeError("V10.1 exec diag anchors")
s=s.replace(old,new)
replace('!strcmp(diag, "14") || !strcmp(diag, "15"));',
        '!strcmp(diag, "14") || !strcmp(diag, "15") || !strcmp(diag, "16"));')
replace('!strcmp(diag,"14") || !strcmp(diag,"15"))) return M55_SUB_MID;',
        '!strcmp(diag,"14") || !strcmp(diag,"15") || !strcmp(diag,"16"))) return M55_SUB_MID;')
replace('!strcmp(h_diag,"14") || !strcmp(h_diag,"15")) && vk_driver_is_turnip();',
        '!strcmp(h_diag,"14") || !strcmp(h_diag,"15") || !strcmp(h_diag,"16")) && vk_driver_is_turnip();')
replace(r"""bool h_enable=h_diag && ((h_diag[0]>='1' && h_diag[0]<='9' && h_diag[1]=='\0') || !strcmp(h_diag,"10") || !strcmp(h_diag,"11") || !strcmp(h_diag,"12") || !strcmp(h_diag,"13") || !strcmp(h_diag,"14") || !strcmp(h_diag,"15"));""",
        r"""bool h_enable=h_diag && ((h_diag[0]>='1' && h_diag[0]<='9' && h_diag[1]=='\0') || !strcmp(h_diag,"10") || !strcmp(h_diag,"11") || !strcmp(h_diag,"12") || !strcmp(h_diag,"13") || !strcmp(h_diag,"14") || !strcmp(h_diag,"15") || !strcmp(h_diag,"16"));""")
replace('(!strcmp(diag,"2") || !strcmp(diag,"11") || !strcmp(diag,"12") || !strcmp(diag,"14") || !strcmp(diag,"15"));',
        '(!strcmp(diag,"2") || !strcmp(diag,"11") || !strcmp(diag,"12") || !strcmp(diag,"14") || !strcmp(diag,"15") || !strcmp(diag,"16"));')
replace('    bool h_shader=h_diag && (!strcmp(h_diag,"14") || !strcmp(h_diag,"15"));',
        '    bool h_shader=h_diag && (!strcmp(h_diag,"14") || !strcmp(h_diag,"15") || !strcmp(h_diag,"16"));')
replace('    m55_compute_cache_on=h_diag && !strcmp(h_diag,"15") && vk_driver_is_turnip();',
r"""    m55_compute_cache_on=h_diag && (!strcmp(h_diag,"15") || !strcmp(h_diag,"16")) && vk_driver_is_turnip();
    atomic_store_explicit(&m55_gpu_detail,h_diag && !strcmp(h_diag,"16"),memory_order_relaxed);
    if(h_enable) LOG("[M55 V10.1] passive GPU diagnostics %d\n",(int)m55_gpu_on());""")
replace("[M55 V10.0] session diag","[M55 V10.1] session diag")
for a in ("vk_wait_seq(seq > s ? s : seq);","vk_wait_seq(s->seq);","cq_resolve_done(s->seq);",
          "vkGetQueryPoolResults(g_vk.dev, q->pool, CQ_MAX, 2",
          "vkCmdWriteTimestamp2(s->main, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, cq[cur_sub].pool, CQ_MAX + 1);",
          "m55_pool_writable(slots[k].seq, done, pending)"):
    if a not in s: raise RuntimeError("V10.1 invariant missing: "+a)
p.write_text(s)
# Host test for pure classification helpers; extract exact runtime code.
a=helper.index("static unsigned m55_gpu_kind(")
b=helper.index("static bool m55_gpu_on(")
test=r"""
#include <stdint.h>
#include <assert.h>
"""+helper[a:b]+r"""
int main(void) {
    assert(m55_gpu_kind(0,0)==0 && m55_gpu_kind(2,0)==1);
    assert(m55_gpu_kind(0,2)==2 && m55_gpu_kind(2,2)==3);
    assert(m55_gpu_zero_kind(1,1,1,1)==0);
    assert(m55_gpu_zero_kind(1,2,1,1)==1);
    assert(m55_gpu_zero_kind(1,2,1,2)==2);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"gpu.c"
    exe=Path(td)/"gpu"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
replace(old,new)
p.write_text(s)
p=root/"runtime/platform/android.c"
s=p.read_text()
replace('strcmp(diag,"14") && strcmp(diag,"15") &&','strcmp(diag,"14") && strcmp(diag,"15") && strcmp(diag,"16") &&')
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-5])")','mode.matches("([1-9]|1[0-6])")')
replace('botwrecomp-V10.0-diag','botwrecomp-V10.1-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.0"','versionName = "0.6.4-beta-m55-v10.1"')
replace("versionCode = 105","versionCode = 106")
p.write_text(s)
print("PASS: V10.1 passive GPU classifications and existing query/sync invariants")
