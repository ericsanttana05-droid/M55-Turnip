#!/usr/bin/env python3
"""V10.2: passive absolute timestamp and slow compute pipeline samples."""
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
        raise RuntimeError("Unexpected V10.2 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
# Keep existing mode 16 and all existing timing/pacing semantics.
# Called only under cq_lock; no additional GPU calls, no correction.
helper=r"""
static unsigned m55_clock_relation(int64_t start,int64_t end,int64_t prior) {
    if(end<=start) return 0;
    if(prior<0 || start>=prior) return 1;
    return end<=prior ? 3 : 2;
}
"""
replace("static _Atomic bool m55_gpu_detail;",helper+"static _Atomic bool m55_gpu_detail;")
replace("       H_GPU_OTHER_NS,H_GPU_GRAPHICS_NS,H_GPU_COMPUTE_NS,H_GPU_MIXED_NS,H_COUNT };",
        """       H_GPU_OTHER_NS,H_GPU_GRAPHICS_NS,H_GPU_COMPUTE_NS,H_GPU_MIXED_NS,
       H_CLOCK_DISJOINT,H_CLOCK_PARTIAL,H_CLOCK_CONTAINED,H_CLOCK_BACK_START,H_CLOCK_BACK_END,
       H_CLOCK_SEQ_BACK,H_CLOCK_BACK_NS,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on())
        LOG("[M55 HORIZON CLOCK] disjoint %llu partial %llu contained %llu backward_start %llu backward_end %llu seq_nonincreasing %llu backward_end_ns %llu\n",
            H(H_CLOCK_DISJOINT),H(H_CLOCK_PARTIAL),H(H_CLOCK_CONTAINED),H(H_CLOCK_BACK_START),
            H(H_CLOCK_BACK_END),H(H_CLOCK_SEQ_BACK),H(H_CLOCK_BACK_NS));
#undef H
}""")
replace("            if (last_end >= 0 && s0 > last_end) idle += s0 - last_end;",
r"""            if(m55_gpu_on()) {
                static uint64_t prev_seq,prev_raw_end,prev_raw_start;
                static unsigned burst=0;
                unsigned relation=m55_clock_relation(s0,s1,last_end);
                bool back_start=prev_seq && se[0]<prev_raw_start;
                bool back_end=prev_seq && se[1]<prev_raw_end;
                bool seq_back=prev_seq && q->seq<=prev_seq;
                if(relation) m55_render_add(H_CLOCK_DISJOINT+relation-1,1);
                if(back_start) m55_render_add(H_CLOCK_BACK_START,1);
                if(back_end) {
                    m55_render_add(H_CLOCK_BACK_END,1);
                    double diff=(double)(prev_raw_end-se[1])*per;
                    if(diff>=0 && diff<1.0e18) m55_render_add(H_CLOCK_BACK_NS,(uint64_t)diff);
                }
                if(seq_back) m55_render_add(H_CLOCK_SEQ_BACK,1);
                // First 24 anomalies, then periodic samples, plus recovery
                // at the first disjoint interval after a contained run.
                static bool contained;
                bool recover=contained && relation==1 && burst<48;
                bool anomaly=back_start || back_end || seq_back || relation==3;
                bool sample=(q->seq&255u)==0 || recover;
                if(anomaly && burst<24) { sample=true; ++burst; }
                if(recover) ++burst;
                if(sample)
                    LOG("[M55 GPU CLOCK SAMPLE] seq %llu prev_seq %llu tick_start %llu tick_end %llu prior_tick_start %llu prior_tick_end %llu ns_start %lld ns_end %lld high_end_ns %lld period_ns %.9g relation %u back_start %u back_end %u seq_back %u recover %u host_ns %llu\n",
                        (unsigned long long)q->seq,(unsigned long long)prev_seq,
                        (unsigned long long)se[0],(unsigned long long)se[1],
                        (unsigned long long)prev_raw_start,(unsigned long long)prev_raw_end,
                        (long long)s0,(long long)s1,(long long)last_end,per,
                        relation,(unsigned)back_start,(unsigned)back_end,(unsigned)seq_back,(unsigned)recover,
                        (unsigned long long)SDL_GetTicksNS());
                contained=relation==3;
                prev_seq=q->seq;prev_raw_start=se[0];prev_raw_end=se[1];
            }
            if (last_end >= 0 && s0 > last_end) idle += s0 - last_end;""")
# hs_t is the existing profiler start immediately before vkCreateComputePipelines.
replace("    m55_shader_end(HS_PIPE_CS,hs_t,m55_shader_vk_result(r));",
r"""    m55_shader_end(HS_PIPE_CS,hs_t,m55_shader_vk_result(r));
#ifdef __ANDROID__
    if(m55_gpu_on() && hs_t) {
        uint64_t elapsed=plat_now_ns()-hs_t;
        if(elapsed>=50000000ull)
            LOG("[M55 SLOW COMPUTE] code %llx local %ux%ux%u words %zu bindings %d result %d ns %llu\n",
                (unsigned long long)cp->code_addr,cp->local[0],cp->local[1],cp->local[2],
                n,cp->p.nbinds,r,(unsigned long long)elapsed);
    }
#endif""")
replace("[M55 V10.1] session diag","[M55 V10.2] session diag")
for a in ("gpu_busy_total += ns;", "if (s1 > last_end) last_end = s1;",
          "vk_wait_seq(seq > s ? s : seq);","cq_resolve_done(s->seq);",
          "q->out[k][1] = delivered;","vkCreateComputePipelines(g_vk.dev, g_vk.pcache, 1, &ci, NULL, &cp->pipe);"):
    if a not in s: raise RuntimeError("V10.2 invariant missing: "+a)
p.write_text(s)
test="#include <stdint.h>\n#include <assert.h>\n"+helper+r"""
int main(void) {
    assert(m55_clock_relation(10,10,0)==0);
    assert(m55_clock_relation(10,9,0)==0);
    assert(m55_clock_relation(10,20,-1)==1);
    assert(m55_clock_relation(10,20,10)==1);
    assert(m55_clock_relation(10,20,15)==2);
    assert(m55_clock_relation(10,20,20)==3);
    assert(m55_clock_relation(10,20,99)==3);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"clock.c"
    exe=Path(td)/"clock"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('botwrecomp-V10.1-diag','botwrecomp-V10.2-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.1"','versionName = "0.6.4-beta-m55-v10.2"')
replace("versionCode = 106","versionCode = 107")
p.write_text(s)
print("PASS: V10.2 clock classifications and original timing invariants")
