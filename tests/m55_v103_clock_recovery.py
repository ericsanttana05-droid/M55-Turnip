#!/usr/bin/env python3
"""V10.3: strictly shadow GPU epoch accounting; never feeds guest or ADPF."""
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
        raise RuntimeError("Unexpected V10.3 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
helper=r"""
// Protected by cq_lock. Conservative hypothesis, not a clock correction.
// A large backwards step followed by two contiguous, non-overlapping,
// increasing spans below the old high-water mark is a candidate new epoch.
typedef struct {
    uint64_t prev_seq,buffered;
    int64_t high,prev_end,candidate_end;
    unsigned count;
    bool initialized;
} M55EpochState;
typedef struct {
    uint64_t credit;
    unsigned started,confirmed,rejected,invalid;
} M55EpochResult;
static M55EpochResult m55_epoch_sample(M55EpochState *st,uint64_t seq,int64_t start,int64_t end) {
    M55EpochResult r={0};
    if(!seq || start<0 || end<=start ||
       (st->initialized && seq<=st->prev_seq)) {
        r.invalid=1;
        if(st->count) { r.rejected=1; st->count=0; st->buffered=0; }
        return r;
    }
    uint64_t raw=(uint64_t)(end-start);
    if(!st->initialized) {
        st->initialized=true;
        st->high=end;
        r.credit=raw;
    } else {
        bool contiguous=seq-st->prev_seq==1;
        if(st->count) {
            if(contiguous && start>=st->candidate_end && end<=st->high &&
               raw<=UINT64_MAX-st->buffered) {
                st->buffered+=raw;
                st->candidate_end=end;
                if(++st->count==3) {
                    r.confirmed=1;
                    r.credit=st->buffered;
                    st->high=end;
                    st->count=0;
                    st->buffered=0;
                }
                goto done;
            }
            r.rejected=1;
            st->count=0;
            st->buffered=0;
        }
        if(contiguous && end<=st->high && st->prev_end>=end &&
           st->prev_end-end>=250000000ll) {
            r.started=1;
            st->count=1;
            st->candidate_end=end;
            st->buffered=raw;
        } else {
            int64_t base=start>st->high ? start : st->high;
            if(end>base) r.credit=(uint64_t)(end-base);
            if(end>st->high) st->high=end;
        }
    }
done:
    st->prev_seq=seq;
    st->prev_end=end;
    return r;
}
"""
replace("static unsigned m55_clock_relation(",helper+"static unsigned m55_clock_relation(")
replace("       H_CLOCK_SEQ_BACK,H_CLOCK_BACK_NS,H_COUNT };",
        """       H_CLOCK_SEQ_BACK,H_CLOCK_BACK_NS,
       H_EPOCH_BASE_NS,H_EPOCH_SHADOW_NS,H_EPOCH_START,H_EPOCH_CONFIRM,
       H_EPOCH_REJECT,H_EPOCH_INVALID,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on())
        LOG("[M55 HORIZON EPOCH] original_ns %llu shadow_ns %llu candidates %llu confirmed %llu rejected %llu invalid %llu\n",
            H(H_EPOCH_BASE_NS),H(H_EPOCH_SHADOW_NS),H(H_EPOCH_START),
            H(H_EPOCH_CONFIRM),H(H_EPOCH_REJECT),H(H_EPOCH_INVALID));
#undef H
}""")
replace("                    uint64_t raw=(uint64_t)(s1-s0);",
r"""                    static M55EpochState m55_epoch;
                    M55EpochResult er=m55_epoch_sample(&m55_epoch,q->seq,s0,s1);
                    m55_render_add(H_EPOCH_BASE_NS,ns);
                    m55_render_add(H_EPOCH_SHADOW_NS,er.credit);
                    if(er.started) m55_render_add(H_EPOCH_START,1);
                    if(er.confirmed) m55_render_add(H_EPOCH_CONFIRM,1);
                    if(er.rejected) m55_render_add(H_EPOCH_REJECT,1);
                    if(er.invalid) m55_render_add(H_EPOCH_INVALID,1);
                    if(er.started || er.confirmed || er.rejected)
                        LOG("[M55 GPU EPOCH EVENT] seq %llu start %u confirmed %u rejected %u high_ns %lld pending %u buffered_ns %llu original_ns %llu shadow_ns %llu\n",
                            (unsigned long long)q->seq,er.started,er.confirmed,er.rejected,
                            (long long)m55_epoch.high,m55_epoch.count,
                            (unsigned long long)m55_epoch.buffered,
                            (unsigned long long)ns,(unsigned long long)er.credit);
                    uint64_t raw=(uint64_t)(s1-s0);""")
replace("[M55 V10.2] session diag","[M55 V10.3] session diag")
for a in ("gpu_busy_total += ns;", "if (s1 > last_end) last_end = s1;",
          "vk_wait_seq(seq > s ? s : seq);","cq_resolve_done(s->seq);",
          "q->out[k][1] = delivered;","if (last_end >= 0 && s0 > last_end) idle += s0 - last_end;",
          "vk_timing_trace_submission(ns, q->presentation);"):
    if a not in s: raise RuntimeError("V10.3 invariant missing: "+a)
p.write_text(s)
test="#include <stdint.h>\n#include <stdbool.h>\n#include <assert.h>\n"+helper+r"""
int main(void) {
    M55EpochState st={0};
    M55EpochResult r=m55_epoch_sample(&st,1,9000000000ll,9100000000ll);
    assert(r.credit==100000000 && !r.started);
    r=m55_epoch_sample(&st,2,9090000000ll,9110000000ll);
    assert(r.credit==10000000 && !r.started);
    r=m55_epoch_sample(&st,3,1000000,2000000);
    assert(r.started && !r.credit && st.count==1);
    r=m55_epoch_sample(&st,4,2000000,3000000);
    assert(!r.credit && st.count==2);
    r=m55_epoch_sample(&st,5,4000000,5000000);
    assert(r.confirmed && r.credit==3000000 && st.high==5000000 && !st.count);
    r=m55_epoch_sample(&st,6,4500000,6000000);
    assert(r.credit==1000000);
    r=m55_epoch_sample(&st,7,4000000,5000000);
    assert(!r.credit && !r.started);
    M55EpochState other={0};
    m55_epoch_sample(&other,10,1000000000,1100000000);
    r=m55_epoch_sample(&other,11,1000,2000);
    assert(r.started);
    r=m55_epoch_sample(&other,12,1100000000,1200000000);
    assert(r.rejected && !r.confirmed && r.credit==100000000);
    r=m55_epoch_sample(&other,13,1000,2000);
    assert(r.started);
    r=m55_epoch_sample(&other,15,2000,3000);
    assert(r.rejected && !r.confirmed && !r.credit);
    r=m55_epoch_sample(&other,14,3000,4000);
    assert(r.invalid && !r.credit);
    r=m55_epoch_sample(&other,16,3000,3000);
    assert(r.invalid);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"epoch.c"
    exe=Path(td)/"epoch"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('botwrecomp-V10.2-diag','botwrecomp-V10.3-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.2"','versionName = "0.6.4-beta-m55-v10.3"')
replace("versionCode = 107","versionCode = 108")
p.write_text(s)
print("PASS: V10.3 shadow epoch classification and original timing invariants")
