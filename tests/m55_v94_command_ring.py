#!/usr/bin/env python3
"""V9.4: bounded submission-ring depth A/B and targeted ring telemetry."""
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
        raise RuntimeError("Unexpected V9.4 anchor: "+old)
    s=s.replace(old,new,1)

policy=r"""enum { M55_SUB_BASE=16, M55_SUB_TRIAL=24 };
static unsigned m55_sub_limit(const char *diag) {
    return diag && !strcmp(diag,"2") ? M55_SUB_TRIAL : M55_SUB_BASE;
}
static unsigned m55_sub_next(unsigned cur,unsigned limit) {
    return (cur+1u)%limit;
}
static unsigned m55_sub_depth_bin(uint64_t submitted,uint64_t done) {
    uint64_t pending=submitted>done ? submitted-done : 0;
    return pending==0 ? 0 : pending<=8 ? 1 : pending<=16 ? 2 : pending<=24 ? 3 : 4;
}
"""
replace("#define SUBS 16  // (LARECOMP_VK_ASYNC submits a frame in chunks: more submissions in flight)",
        "#define SUBS 24  // static capacity; runtime limit set before recording starts\n"+policy+
        "static unsigned m55_sub_slots=M55_SUB_BASE;\n"
        "_Static_assert(SUBS == M55_SUB_TRIAL, \"ring capacity mismatch\");")
# No change to slot ordering or retirement. Existing query/pool arrays use
# the capacity, including optional full profiling and idle reset paths.
replace("    cur_sub = (cur_sub + 1) % SUBS;",
"""#ifdef __ANDROID__
    cur_sub = (int)m55_sub_next((unsigned)cur_sub,m55_sub_slots);
#else
    cur_sub = (cur_sub + 1) % SUBS;
#endif""")
replace("        for (int i = 0; i < SUBS; i++)\n            if ((cq[i].n || cq[i].ts)",
        "        for (int i = 0; i < (int)m55_sub_slots; i++)\n            if ((cq[i].n || cq[i].ts)")
replace("       H_Q_GAME_OK,H_Q_GAME_FAIL,H_Q_BUSY_NS,H_Q_PACE_ZERO,H_Q_PACE_VALID,H_COUNT };",
        """       H_Q_GAME_OK,H_Q_GAME_FAIL,H_Q_BUSY_NS,H_Q_PACE_ZERO,H_Q_PACE_VALID,
       H_RING_REUSE,H_RING_FRESH,H_RING_CACHED,H_RING_WAIT_NS,
       H_DEPTH_0,H_DEPTH_8,H_DEPTH_16,H_DEPTH_24,H_DEPTH_MORE,
       H_CHUNK_TRIGGER,H_SPLIT_TRIGGER,H_COUNT };""")
replace("#undef H\n}",
r"""    LOG("[M55 HORIZON RING] slots %u reuse %llu fresh %llu cached_at_entry %llu reuse_wait_ns %llu depth0 %llu depth1_8 %llu depth9_16 %llu depth17_24 %llu depth_gt24 %llu chunk_triggers %llu split_triggers %llu\n",
        m55_sub_slots,H(H_RING_REUSE),H(H_RING_FRESH),H(H_RING_CACHED),H(H_RING_WAIT_NS),
        H(H_DEPTH_0),H(H_DEPTH_8),H(H_DEPTH_16),H(H_DEPTH_24),H(H_DEPTH_MORE),
        H(H_CHUNK_TRIGGER),H(H_SPLIT_TRIGGER));
#undef H
}""")
replace('        wait_why = "ring slot";\n        vk_wait_seq(s->seq);\n        cq_resolve_done(s->seq);',
"""#ifdef __ANDROID__
        bool h_ring=m55_render_on();
        uint64_t h_ring_start=0;
        if(h_ring) {
            uint64_t cached=atomic_load_explicit(&done_cached,memory_order_acquire);
            m55_render_add(s->seq ? H_RING_REUSE : H_RING_FRESH,1);
            if(s->seq && s->seq<=cached) m55_render_add(H_RING_CACHED,1);
            m55_render_add(H_DEPTH_0+m55_sub_depth_bin(submit_seq,cached),1);
            h_ring_start=SDL_GetTicksNS();
        }
#endif
        wait_why = "ring slot";
        vk_wait_seq(s->seq);
#ifdef __ANDROID__
        if(h_ring && s->seq) m55_render_add(H_RING_WAIT_NS,SDL_GetTicksNS()-h_ring_start);
#endif
        cq_resolve_done(s->seq);""")
# Count only optional policy triggers (not guaranteed actual submissions).
replace("        if (ch > 0 && vk_async_on() && last_submit_ns && SDL_GetTicksNS() - last_submit_ns > (uint64_t)ch * 1000 && !no_chunks_now())\n            submit_profiled_split(GP_PASS_CHUNK);",
"""        if (ch > 0 && vk_async_on() && last_submit_ns && SDL_GetTicksNS() - last_submit_ns > (uint64_t)ch * 1000 && !no_chunks_now()) {
            if(m55_render_on()) m55_render_add(H_CHUNK_TRIGGER,1);
            submit_profiled_split(GP_PASS_CHUNK);
        }""")
replace("    submit_profiled_split(GP_LONG_PASS);\n#endif\n}\n\nstatic void exec_list(uint64_t handle, int depth)",
        "    if(m55_render_on()) m55_render_add(H_SPLIT_TRIGGER,1);\n    submit_profiled_split(GP_LONG_PASS);\n#endif\n}\n\nstatic void exec_list(uint64_t handle, int depth)")
# Correct V9.3 feedback counter: read before upstream resets it.
render=r"""        LOG("[M55 HORIZON RENDER] draws %llu passes %llu dispatches %llu flushes %llu feedback_copies %llu\n",
            (unsigned long long)stat_draws,(unsigned long long)stat_passes,
            (unsigned long long)stat_dispatches,(unsigned long long)stat_flushes,
            (unsigned long long)stat_feedback_copies);
"""
replace(render,"")
anchor="    stat_feedback_copies = stat_feedback_reads = stat_inplace_breaks = stat_upload_bytes = stat_build_wait_ns = stat_pipe_binds = stat_set_binds = 0;"
replace(anchor,"#ifdef __ANDROID__\n    if(m55_render_on()) {\n"+render+"    }\n#endif\n"+anchor)
# Mode 6 is adaptive memory with baseline 16-slot ring. Modes 3/4/5
# retain their fixed UBO modes and 16 slots. Mode 1 keeps no pool.
old='diag && (!strcmp(diag, "1") || !strcmp(diag, "2") || !strcmp(diag, "3") || !strcmp(diag, "4") || !strcmp(diag, "5"))'
new=old[:-1]+' || !strcmp(diag, "6"))'
if s.count(old)!=2: raise RuntimeError("Unexpected exec diag anchors")
s=s.replace(old,new)
replace('!strcmp(diag, "4") || !strcmp(diag, "5"));',
        '!strcmp(diag, "4") || !strcmp(diag, "5") || !strcmp(diag, "6"));')
replace("h_diag[0]<='5'","h_diag[0]<='6'")
replace("    atomic_store_explicit(&m55_render_diag,h_enable,memory_order_relaxed);",
r"""    m55_sub_slots=m55_sub_limit(h_diag);
    atomic_store_explicit(&m55_render_diag,h_enable,memory_order_relaxed);
    if(h_enable) LOG("[M55 V9.4] submission ring active %u capacity %u; unchanged retirement\n",m55_sub_slots,(unsigned)SUBS);""")
# Fence ring must remain larger than the experimental submission ring.
replace("#define SEQ_FENCES 64","#define SEQ_FENCES 64\n#ifdef __ANDROID__\n_Static_assert(SUBS < SEQ_FENCES, \"submission ring must fit fence ring\");\n#endif")
assert "vk_wait_seq(s->seq);" in s and "cq_resolve_done(s->seq);" in s
assert "vkResetDescriptorPool(g_vk.dev, s->pools[i], 0)" in s
assert "vkResetCommandPool(g_vk.dev, s->cpool, 0)" in s
assert "static Sub subs[SUBS];" in s and "static CounterQ cq[SUBS];" in s
assert ".queryCount = SUBS * 2" in s
assert policy in s
test=r"""
#include <stdint.h>
#include <string.h>
#include <assert.h>
"""+policy+r"""
int main(void) {
    assert(m55_sub_limit(0)==16);
    assert(m55_sub_limit("2")==24);
    assert(m55_sub_limit("6")==16);
    assert(m55_sub_limit("3")==16);
    assert(m55_sub_limit("20")==16);
    for(unsigned n=16;n<=24;n+=8) {
        unsigned slot=0;
        for(unsigned i=0;i<10000;i++) {
            assert(slot==i%n);
            slot=m55_sub_next(slot,n);
        }
    }
    assert(m55_sub_depth_bin(0,0)==0);
    assert(m55_sub_depth_bin(8,9)==0);
    assert(m55_sub_depth_bin(9,1)==1);
    assert(m55_sub_depth_bin(10,1)==2);
    assert(m55_sub_depth_bin(17,1)==2);
    assert(m55_sub_depth_bin(18,1)==3);
    assert(m55_sub_depth_bin(25,1)==3);
    assert(m55_sub_depth_bin(26,1)==4);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"ring.c"
    exe=Path(td)/"ring"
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
replace('versionName = "0.6.4-beta-m55-v9.3"','versionName = "0.6.4-beta-m55-v9.4"')
replace("versionCode = 98","versionCode = 99")
p.write_text(s)
print("PASS: V9.4 bounded ring wrap, fixed control, depth bins and retirement anchors")
