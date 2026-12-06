#!/usr/bin/env python3
"""V10.4: paired shadow pacing windows, no policy changes."""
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
        raise RuntimeError("Unexpected V10.4 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
helper=r"""
// Writer and snapshot reader use cq_lock. Reader never waits for it.
typedef struct {
    uint64_t original,shadow,raw,events,confirmed,rejected,invalid,positive;
    unsigned pending;
} M55PaceSnapshot;
static M55PaceSnapshot m55_pace_snapshot;
static unsigned m55_pace_class(uint64_t original,uint64_t shadow,uint64_t raw,uint64_t period) {
    unsigned flags=0;
    if(!original) flags|=1u;
    if(!shadow) flags|=2u;
    if(shadow>raw || original>raw) flags|=4u;
    if(shadow>period) flags|=8u;
    if(original>period) flags|=16u;
    if(shadow>original) flags|=32u;
    if(shadow<original) flags|=64u;
    return flags;
}
static bool m55_pace_crosses_epoch(M55PaceSnapshot a,M55PaceSnapshot b) {
    return a.pending || b.pending || a.events!=b.events || a.invalid!=b.invalid;
}
"""
replace("static unsigned m55_clock_relation(",helper+"static unsigned m55_clock_relation(")
replace("       H_EPOCH_REJECT,H_EPOCH_INVALID,H_COUNT };",
        """       H_EPOCH_REJECT,H_EPOCH_INVALID,
       H_PF_VALID,H_PF_FIRST_HITCH,H_PF_LOCK_SKIP,H_PF_REBASE,H_PF_EPOCH,H_PF_NOQUERY,
       H_PF_ORIG_NS,H_PF_SHADOW_NS,H_PF_RAW_NS,H_PF_WALL_NS,
       H_PF_ORIG_ZERO,H_PF_SHADOW_ZERO,H_PF_RECOVERED_ZERO,H_PF_RAW_EXCEED,
       H_PF_SHADOW_WALL,H_PF_ORIG_WALL,H_PF_SHADOW_GT,H_PF_SHADOW_LT,
       H_PF_ORIG_30,H_PF_SHADOW_30,H_PF_ORIG_60,H_PF_SHADOW_60,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on()) {
        LOG("[M55 HORIZON SHADOW PACE] valid %llu first_hitch %llu lock_skip %llu rebase %llu epoch_window %llu no_query %llu original_ns %llu shadow_ns %llu raw_ns %llu wall_ns %llu\n",
            H(H_PF_VALID),H(H_PF_FIRST_HITCH),H(H_PF_LOCK_SKIP),H(H_PF_REBASE),H(H_PF_EPOCH),H(H_PF_NOQUERY),
            H(H_PF_ORIG_NS),H(H_PF_SHADOW_NS),H(H_PF_RAW_NS),H(H_PF_WALL_NS));
        LOG("[M55 HORIZON SHADOW QUALITY] original_zero %llu shadow_zero %llu recovered_zero %llu exceeds_raw %llu shadow_gt_wall %llu original_gt_wall %llu shadow_gt_original %llu shadow_lt_original %llu original_over30 %llu shadow_over30 %llu original_over60 %llu shadow_over60 %llu\n",
            H(H_PF_ORIG_ZERO),H(H_PF_SHADOW_ZERO),H(H_PF_RECOVERED_ZERO),H(H_PF_RAW_EXCEED),
            H(H_PF_SHADOW_WALL),H(H_PF_ORIG_WALL),H(H_PF_SHADOW_GT),H(H_PF_SHADOW_LT),
            H(H_PF_ORIG_30),H(H_PF_SHADOW_30),H(H_PF_ORIG_60),H(H_PF_SHADOW_60));
    }
#undef H
}""")
replace("                    M55EpochResult er=m55_epoch_sample(&m55_epoch,q->seq,s0,s1);",
r"""                    M55EpochResult er=m55_epoch_sample(&m55_epoch,q->seq,s0,s1);
                    m55_pace_snapshot.original+=ns;
                    m55_pace_snapshot.shadow+=er.credit;
                    m55_pace_snapshot.raw+=(uint64_t)(s1-s0);
                    ++m55_pace_snapshot.positive;
                    m55_pace_snapshot.events+=er.started+er.confirmed+er.rejected;
                    m55_pace_snapshot.confirmed+=er.confirmed;
                    m55_pace_snapshot.rejected+=er.rejected;
                    m55_pace_snapshot.invalid+=er.invalid;
                    m55_pace_snapshot.pending=m55_epoch.count;""")
# Same nonblocking capture before original early return. Never mutate the
# original pacing variables or use our deltas for ADPF/guest timings.
replace("    if (first || p > 100000000ull) return;  // (loading, a hitch: not a pace)",
r"""#ifdef __ANDROID__
    if(m55_gpu_on()) {
        static M55PaceSnapshot prev;
        static bool have_prev;
        static uint64_t samples;
        bool boundary=first || p>100000000ull;
        if(boundary) m55_render_add(H_PF_FIRST_HITCH,1);
        if(pthread_mutex_trylock(&cq_lock)!=0) {
            have_prev=false;
            m55_render_add(H_PF_LOCK_SKIP,1);
        } else {
            M55PaceSnapshot cur=m55_pace_snapshot;
            pthread_mutex_unlock(&cq_lock);
            if(!have_prev || boundary) {
                if(!boundary) m55_render_add(H_PF_REBASE,1);
            } else if(m55_pace_crosses_epoch(prev,cur)) {
                m55_render_add(H_PF_EPOCH,1);
            } else if(cur.positive==prev.positive) {
                m55_render_add(H_PF_NOQUERY,1);
            } else {
                uint64_t orig=cur.original-prev.original;
                uint64_t shadow=cur.shadow-prev.shadow;
                uint64_t raw=cur.raw-prev.raw;
                unsigned f=m55_pace_class(orig,shadow,raw,p);
                m55_render_add(H_PF_VALID,1);
                m55_render_add(H_PF_ORIG_NS,orig);
                m55_render_add(H_PF_SHADOW_NS,shadow);
                m55_render_add(H_PF_RAW_NS,raw);
                m55_render_add(H_PF_WALL_NS,p);
                if(f&1u) m55_render_add(H_PF_ORIG_ZERO,1);
                if(f&2u) m55_render_add(H_PF_SHADOW_ZERO,1);
                if((f&3u)==1u) m55_render_add(H_PF_RECOVERED_ZERO,1);
                if(f&4u) m55_render_add(H_PF_RAW_EXCEED,1);
                if(f&8u) m55_render_add(H_PF_SHADOW_WALL,1);
                if(f&16u) m55_render_add(H_PF_ORIG_WALL,1);
                if(f&32u) m55_render_add(H_PF_SHADOW_GT,1);
                if(f&64u) m55_render_add(H_PF_SHADOW_LT,1);
                if(orig>33333333ull) m55_render_add(H_PF_ORIG_30,1);
                if(shadow>33333333ull) m55_render_add(H_PF_SHADOW_30,1);
                if(orig>16666667ull) m55_render_add(H_PF_ORIG_60,1);
                if(shadow>16666667ull) m55_render_add(H_PF_SHADOW_60,1);
                if(!(++samples&63u))
                    LOG("[M55 SHADOW PACE SAMPLE] host_ns %llu period_ns %llu original_ns %llu shadow_ns %llu raw_ns %llu positive %llu flags %u epochs %llu\n",
                        (unsigned long long)now,(unsigned long long)p,
                        (unsigned long long)orig,(unsigned long long)shadow,
                        (unsigned long long)raw,(unsigned long long)(cur.positive-prev.positive),
                        f,(unsigned long long)cur.confirmed);
            }
            prev=cur;have_prev=true;
        }
    }
#endif
    if (first || p > 100000000ull) return;  // (loading, a hitch: not a pace)""")
replace("[M55 V10.3] session diag","[M55 V10.4] session diag")
for a in ("gpu_busy_total += ns;", "if (s1 > last_end) last_end = s1;",
          "vk_wait_seq(seq > s ? s : seq);","cq_resolve_done(s->seq);",
          "q->out[k][1] = delivered;","g_pace_gpu_ms = gpu / 1e6;",
          "plat_frame_work_gpu((uint64_t)(hint_busy * 1e6), no_gpu ? 0 : gpu, budget, (uint64_t)(game_busy * 1e6));"):
    if a not in s: raise RuntimeError("V10.4 invariant missing: "+a)
p.write_text(s)
test="#include <stdint.h>\n#include <stdbool.h>\n#include <assert.h>\n"+helper+r"""
int main(void) {
    assert(m55_pace_class(0,0,10,10)==3);
    assert(m55_pace_class(0,10,10,10)==33);
    assert(m55_pace_class(10,5,10,10)==64);
    assert(m55_pace_class(15,15,10,12)==28);
    assert(m55_pace_class(10,10,10,10)==0);
    M55PaceSnapshot a=m55_pace_snapshot,b=a;
    assert(!m55_pace_crosses_epoch(a,b));
    b.pending=1;assert(m55_pace_crosses_epoch(a,b));
    b=a;b.events=1;assert(m55_pace_crosses_epoch(a,b));
    b=a;b.invalid=1;assert(m55_pace_crosses_epoch(a,b));
    b=a;b.positive=1;assert(!m55_pace_crosses_epoch(a,b));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"pace.c"
    exe=Path(td)/"pace"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('botwrecomp-V10.3-diag','botwrecomp-V10.4-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.3"','versionName = "0.6.4-beta-m55-v10.4"')
replace("versionCode = 108","versionCode = 109")
p.write_text(s)
print("PASS: V10.4 shadow pacing classifications and original timing invariants")
