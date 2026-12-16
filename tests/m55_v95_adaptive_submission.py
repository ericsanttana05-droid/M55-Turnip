#!/usr/bin/env python3
"""V9.5: queue-pressure-aware optional chunk/split scheduling."""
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
        raise RuntimeError("Unexpected V9.5 anchor: "+old)
    s=s.replace(old,new,1)

# Mode 7 preserves the V9.4 24-slot reference, mode 6 the 16-slot reference.
replace('return diag && !strcmp(diag,"2") ? M55_SUB_TRIAL : M55_SUB_BASE;',
        'return diag && (!strcmp(diag,"2") || !strcmp(diag,"7")) ? M55_SUB_TRIAL : M55_SUB_BASE;')
policy=r"""
// These deadlines apply only to built-in OPTIONAL time-based submissions.
// No explicit flush, present, barrier, game fence or retirement is delayed
// by this helper. At most double the original default deadline.
static unsigned m55_pressure_bin(uint64_t depth) {
    return depth<12 ? 0u : depth<18 ? 1u : 2u;
}
static uint64_t m55_optional_deadline(uint64_t base,uint64_t depth) {
    unsigned bin=m55_pressure_bin(depth);
    return bin==0 ? base : bin==1 ? base+base/2 : base*2;
}
static bool m55_optional_defer(uint64_t elapsed,uint64_t base,uint64_t depth) {
    return elapsed<=m55_optional_deadline(base,depth);
}
"""
replace("       H_CHUNK_TRIGGER,H_SPLIT_TRIGGER,H_COUNT };",
        """       H_CHUNK_TRIGGER,H_SPLIT_TRIGGER,
       H_CHUNK_DEFER,H_SPLIT_DEFER,H_CHUNK_MED,H_CHUNK_HIGH,H_SPLIT_MED,H_SPLIT_HIGH,
       H_UBO_BUSY_LOW,H_UBO_BUSY_MED,H_UBO_BUSY_HIGH,
       H_SYNC_CALLS,H_SYNC_FUTURE,H_SYNC_BACKLOG,H_SYNC_UNKNOWN,H_COUNT };""")
replace("static _Atomic bool m55_render_diag;",
        "static _Atomic bool m55_render_diag;\nstatic bool m55_adapt_chunk, m55_adapt_split;")
anchor="static void m55_render_report(void) {"
replace(anchor,policy+r"""
static bool m55_pressure_known(void) {
    // Never query the driver here. On Turnip/KGSL the waiter already
    // publishes a conservative completion sequence.
    return seq_thread>0 && seq_fences_on;
}
static uint64_t m55_cached_depth(uint64_t submitted) {
    uint64_t done=atomic_load_explicit(&done_cached,memory_order_acquire);
    return submitted>done ? submitted-done : 0;
}
static bool m55_should_defer(bool split,uint64_t elapsed,uint64_t base) {
    if(!(split ? m55_adapt_split : m55_adapt_chunk) || !m55_pressure_known())
        return false;
    uint64_t depth=m55_cached_depth(submit_seq);
    unsigned bin=m55_pressure_bin(depth);
    if(bin==1) m55_render_add(split ? H_SPLIT_MED : H_CHUNK_MED,1);
    if(bin==2) m55_render_add(split ? H_SPLIT_HIGH : H_CHUNK_HIGH,1);
    if(!m55_optional_defer(elapsed,base,depth)) return false;
    m55_render_add(split ? H_SPLIT_DEFER : H_CHUNK_DEFER,1);
    return true;
}
"""+anchor)
replace("#undef H\n}",
r"""    LOG("[M55 HORIZON PRESSURE] chunk_adaptive %u split_adaptive %u chunk_defer %llu split_defer %llu chunk_med %llu chunk_high %llu split_med %llu split_high %llu ubo_busy_low %llu ubo_busy_med %llu ubo_busy_high %llu sync_calls %llu sync_future %llu sync_backlog_sum %llu sync_unknown %llu\n",
        (unsigned)m55_adapt_chunk,(unsigned)m55_adapt_split,
        H(H_CHUNK_DEFER),H(H_SPLIT_DEFER),H(H_CHUNK_MED),H(H_CHUNK_HIGH),
        H(H_SPLIT_MED),H(H_SPLIT_HIGH),H(H_UBO_BUSY_LOW),H(H_UBO_BUSY_MED),
        H(H_UBO_BUSY_HIGH),H(H_SYNC_CALLS),H(H_SYNC_FUTURE),H(H_SYNC_BACKLOG),H(H_SYNC_UNKNOWN));
#undef H
}""")
replace("""        if (ch > 0 && vk_async_on() && last_submit_ns && SDL_GetTicksNS() - last_submit_ns > (uint64_t)ch * 1000 && !no_chunks_now()) {
            if(m55_render_on()) m55_render_add(H_CHUNK_TRIGGER,1);
            submit_profiled_split(GP_PASS_CHUNK);
        }""",
        """        if (ch > 0 && vk_async_on() && last_submit_ns) {
            uint64_t elapsed=SDL_GetTicksNS()-last_submit_ns, base=(uint64_t)ch*1000;
            if(elapsed>base && !no_chunks_now() &&
               !(AB("chunk")<0 && m55_should_defer(false,elapsed,base))) {
                if(m55_render_on()) m55_render_add(H_CHUNK_TRIGGER,1);
                submit_profiled_split(GP_PASS_CHUNK);
            }
        }""")
replace("    if (elapsed <= split_ns || no_chunks_now()) return;",
        """    if (elapsed <= split_ns || no_chunks_now()) return;
    if (AB("split")<0 && m55_should_defer(true,elapsed,split_ns)) return;""")
# Attribute only rejected pool allocations; retain all exact equality,
# completion and fallback checks and do not scan more UBO slots.
replace("    if (k < 0) {\n        atomic_fetch_add_explicit(&m55_pool_busy, 1, memory_order_relaxed);",
        """    if (k < 0) {
        if(m55_render_on() && m55_pressure_known())
            m55_render_add(H_UBO_BUSY_LOW+m55_pressure_bin(m55_cached_depth(submit_seq)),1);
        atomic_fetch_add_explicit(&m55_pool_busy, 1, memory_order_relaxed);""")
replace('    wait_why = seq > s ? "SyncWait (fence not submitted yet)" : "SyncWait";',
        """    wait_why = seq > s ? "SyncWait (fence not submitted yet)" : "SyncWait";
#ifdef __ANDROID__
    if(m55_render_on()) {
        m55_render_add(H_SYNC_CALLS,1);
        if(seq>s) m55_render_add(H_SYNC_FUTURE,1);
        if(m55_pressure_known()) {
            uint64_t target=seq>s ? s : seq;
            m55_render_add(H_SYNC_BACKLOG,m55_cached_depth(target));
        } else m55_render_add(H_SYNC_UNKNOWN,1);
    }
#endif""")
old='diag && (!strcmp(diag, "1") || !strcmp(diag, "2") || !strcmp(diag, "3") || !strcmp(diag, "4") || !strcmp(diag, "5") || !strcmp(diag, "6"))'
new=old[:-1]+' || !strcmp(diag, "7"))'
if s.count(old)!=2: raise RuntimeError("Unexpected exec diag anchors")
s=s.replace(old,new)
replace('!strcmp(diag, "5") || !strcmp(diag, "6"));',
        '!strcmp(diag, "5") || !strcmp(diag, "6") || !strcmp(diag, "7"));')
replace("h_diag[0]<='6'","h_diag[0]<='7'")
replace("    m55_sub_slots=m55_sub_limit(h_diag);",
r"""    m55_sub_slots=m55_sub_limit(h_diag);
    extern bool vk_driver_is_turnip(void);
    bool adapt=h_diag && !strcmp(h_diag,"2") && vk_driver_is_turnip();
    // Explicit upstream overrides, including 0, always win.
    m55_adapt_chunk=adapt && !getenv("LARECOMP_VK_CHUNK_US");
    m55_adapt_split=adapt && !getenv("LARECOMP_VK_SPLIT_US");
    if(h_enable) LOG("[M55 V9.5] optional submission pressure control: chunk %d split %d; thresholds 12/18; 1x/1.5x/2x\n",
        (int)m55_adapt_chunk,(int)m55_adapt_split);""")
# Preserve original mandatory operations and pool checks.
for a in ("vk_wait_seq(s->seq);","cq_resolve_done(s->seq);","vk_wait_seq(seq > s ? s : seq);",
          "vkResetCommandPool(g_vk.dev, s->cpool, 0)","vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence)",
          "m55_pool_writable(slots[k].seq, done, pending)","if (dl_on == 2) renderer_flush();"):
    if a not in s: raise RuntimeError("V9.5 invariant missing: "+a)
ring=s[s.index("enum { M55_SUB_BASE"):s.index("static unsigned m55_sub_slots")]
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
"""+ring+policy+r"""
int main(void) {
    assert(m55_sub_limit("2")==24 && m55_sub_limit("7")==24);
    assert(m55_sub_limit("6")==16 && m55_sub_limit("3")==16);
    assert(m55_sub_next(23,24)==0 && m55_sub_next(15,16)==0);
    assert(m55_sub_depth_bin(25,1)==3);
    assert(m55_pressure_bin(11)==0 && m55_pressure_bin(12)==1);
    assert(m55_pressure_bin(17)==1 && m55_pressure_bin(18)==2);
    assert(m55_optional_deadline(2000000,0)==2000000);
    assert(m55_optional_deadline(2000000,12)==3000000);
    assert(m55_optional_deadline(2000000,18)==4000000);
    assert(m55_optional_deadline(3000000,24)==6000000);
    assert(!m55_optional_defer(2000001,2000000,11));
    assert(m55_optional_defer(2000001,2000000,12));
    assert(!m55_optional_defer(3000001,2000000,12));
    assert(m55_optional_defer(3999999,2000000,24));
    assert(!m55_optional_defer(4000001,2000000,24));
    for(unsigned d=0;d<65;d++) {
        assert(m55_optional_deadline(3000000,d)>=3000000);
        assert(m55_optional_deadline(3000000,d)<=6000000);
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"pressure.c"
    exe=Path(td)/"pressure"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
replace(old,new)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.4"','versionName = "0.6.4-beta-m55-v9.5"')
replace("versionCode = 99","versionCode = 100")
p.write_text(s)
print("PASS: V9.5 bounded optional deadlines, mode controls, and mandatory synchronization anchors")
