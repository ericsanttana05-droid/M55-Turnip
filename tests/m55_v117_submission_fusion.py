#!/usr/bin/env python3
"""V11.7: optional chunk interval trial and matched ring recycle timings."""
from pathlib import Path
import re
import subprocess
import tempfile
import sys
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def replace(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("Unexpected V11.7 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"26"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"27"))',text)
    if not n: raise RuntimeError("V11.7 missing mode 26 checks")
    return text
s=extend_mode(s)
# Do not inherit mode25/26's extra pass or lifecycle profiler. Match
# the lightweight baseline (17), with the same recycle sampling in both.
pure=r"""
static long m55_sf_chunk(long original,bool explicit_override,bool trial,bool turnip) {
    return !explicit_override && trial && turnip && original==2000 ? 3000 : original;
}
static bool m55_sf_select(uint64_t ordinal) {
    return (ordinal&15u)==(((ordinal>>4)*11u+5u)&15u);
}
"""
helper=pure+r"""
enum { SF_WAIT,SF_QUERY,SF_LEGACY,SF_DESCRIPTOR,SF_COMMAND,SF_POST,SF_COUNT };
typedef struct { uint64_t last,ns[SF_COUNT]; } M55RecycleProbe;
static _Atomic uint64_t m55_sf_ns[SF_COUNT],m55_sf_samples,m55_sf_pools,m55_sf_cpool;
static inline bool m55_sf_on(void) {
#ifdef __ANDROID__
    static _Thread_local int enabled=-1;
    if(enabled<0) {
        const char *e=getenv("LARECOMP_M55_DIAG");
        enabled=e && (!strcmp(e,"17") || !strcmp(e,"27"));
    }
    return enabled;
#else
    return false;
#endif
}
static inline bool m55_sf_sample(void) {
    static _Thread_local uint64_t ordinal;
    return m55_sf_on() && m55_sf_select(ordinal++);
}
static inline void m55_sf_step(M55RecycleProbe *p,unsigned phase) {
    if(p) {
        uint64_t now=SDL_GetTicksNS();
        p->ns[phase]=now-p->last;
        p->last=now;
    }
}
static inline void m55_sf_commit(M55RecycleProbe *p,unsigned pools,bool cpool) {
    if(!p) return;
    for(unsigned i=0;i<SF_COUNT;i++)
        atomic_fetch_add_explicit(&m55_sf_ns[i],p->ns[i],memory_order_relaxed);
    atomic_fetch_add_explicit(&m55_sf_pools,pools,memory_order_relaxed);
    atomic_fetch_add_explicit(&m55_sf_cpool,cpool,memory_order_relaxed);
    atomic_fetch_add_explicit(&m55_sf_samples,1,memory_order_relaxed);
}
#ifdef __ANDROID__
static void m55_sf_report(void) {
    uint64_t samples=atomic_exchange_explicit(&m55_sf_samples,0,memory_order_relaxed);
    uint64_t pools=atomic_exchange_explicit(&m55_sf_pools,0,memory_order_relaxed);
    uint64_t cpool=atomic_exchange_explicit(&m55_sf_cpool,0,memory_order_relaxed);
    uint64_t n[SF_COUNT];
    for(unsigned i=0;i<SF_COUNT;i++)
        n[i]=atomic_exchange_explicit(&m55_sf_ns[i],0,memory_order_relaxed);
    if(!samples) return;
    LOG("[M55 HORIZON RECYCLE] samples %llu descriptor_pools %llu command_pools %llu wait_ns %llu query_ns %llu legacy_ns %llu descriptor_ns %llu command_ns %llu post_ns %llu\n",
        (unsigned long long)samples,(unsigned long long)pools,(unsigned long long)cpool,
        (unsigned long long)n[SF_WAIT],(unsigned long long)n[SF_QUERY],(unsigned long long)n[SF_LEGACY],
        (unsigned long long)n[SF_DESCRIPTOR],(unsigned long long)n[SF_COMMAND],(unsigned long long)n[SF_POST]);
}
#endif
"""
replace("static uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;",helper+"\nstatic uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;")
replace("#undef H\n}",r"""    if(m55_sf_on()) m55_sf_report();
#undef H
}""")
# The only scheduling change is the default optional pass-boundary chunk
# interval on Turnip. Explicit env and AB overrides keep precedence.
replace("            chunk = e ? atol(e) : vk_driver_is_qualcomm() ? 0 : 2000;",
r"""            chunk = e ? atol(e) : vk_driver_is_qualcomm() ? 0 : 2000;
            if(m55_sf_on()) {
                const char *mode=getenv("LARECOMP_M55_DIAG");
                extern bool vk_driver_is_turnip(void);
                bool trial=mode && !strcmp(mode,"27");
                chunk=m55_sf_chunk(chunk,e!=NULL,trial,trial && vk_driver_is_turnip());
                LOG("[M55 V11.7 SUBMISSION FUSION] diag %s chunk_us %ld explicit %d trial %d\n",
                    mode,chunk,(int)(e!=NULL),(int)trial);
            }""")
# Sample recycled slots, not calls that return the already active slot.
# No timing or state changes to the fence/query/reset sequence.
a=s.index("static Sub *sub(void) {")
b=s.index("\n}\n",a)+3
part=s[a:b]
def local(old,new):
    global part
    if part.count(old)!=1:
        raise RuntimeError("Unexpected V11.7 recycle anchor (%d matches): %s"%(part.count(old),old))
    part=part.replace(old,new,1)
local('        wait_why = "ring slot";',
      """        M55RecycleProbe sf_storage;
        M55RecycleProbe *sf=m55_sf_sample() ? &sf_storage : NULL;
        if(sf) sf->last=SDL_GetTicksNS();
        wait_why = "ring slot";""")
local("        vk_wait_seq(s->seq);","        vk_wait_seq(s->seq);\n        m55_sf_step(sf,SF_WAIT);")
local("        cq_resolve_done(s->seq);","        cq_resolve_done(s->seq);\n        m55_sf_step(sf,SF_QUERY);")
local("        for (int i = 0; i < s->npools; i++) vkResetDescriptorPool(g_vk.dev, s->pools[i], 0);",
      """        m55_sf_step(sf,SF_LEGACY);
        for (int i = 0; i < s->npools; i++) vkResetDescriptorPool(g_vk.dev, s->pools[i], 0);
        m55_sf_step(sf,SF_DESCRIPTOR);""")
local("        if (s->cpool) vkResetCommandPool(g_vk.dev, s->cpool, 0);",
      "        if (s->cpool) vkResetCommandPool(g_vk.dev, s->cpool, 0);\n        m55_sf_step(sf,SF_COMMAND);")
local("        s->main_begun = s->upload_begun = false;",
      """        s->main_begun = s->upload_begun = false;
        m55_sf_step(sf,SF_POST);
        if(sf) m55_sf_commit(sf,(unsigned)s->npools,s->cpool!=VK_NULL_HANDLE);""")
s=s[:a]+part+s[b:]
replace("[M55 V11.6] session diag","[M55 V11.7] session diag")
for x in ('long ch = chunk > 0 && AB("chunk") == 1 ? 500 : chunk;',
          'if(elapsed>base && !no_chunks_now() &&',
          '!(AB("chunk")<0 && m55_should_defer(false,elapsed,base)))',
          'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;',
          'm55_adapt_chunk=adapt && !getenv("LARECOMP_VK_CHUNK_US");',
          'if (elapsed <= split_ns || no_chunks_now()) return;',
          'if (AB("split")<0 && m55_should_defer(true,elapsed,split_ns)) return;',
          "vk_wait_seq(s->seq);","cq_resolve_done(s->seq);",
          "vk_wait_seq(seq > s ? s : seq);",
          "vkResetDescriptorPool(g_vk.dev, s->pools[i], 0);",
          "vkResetCommandPool(g_vk.dev, s->cpool, 0);",
          "vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence)",
          "if (in_pass && !st.rt_dirty) return;",
          'if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);',
          "pass_written = cleared_at_load;",
          "m55_pool_writable(slots[k].seq, done, pending)",
          'm55_fusion=diag && !strcmp(diag,"24") && vk_driver_is_turnip();',
          'm55_full_copy=diag && (!strcmp(diag,"22") || !strcmp(diag,"23")) && vk_driver_is_turnip();',
          'm55_success_cooldown=m55_full_copy && diag && !strcmp(diag,"23");',
          'enabled=e && (!strcmp(e,"25") || !strcmp(e,"26"));',
          'enabled=e && !strcmp(e,"26");',
          'offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;',
          "gpu_busy_total += ns;","q->out[k][1] = delivered;"):
    if x not in s: raise RuntimeError("V11.7 invariant missing: "+x)
# Compile the actual pure new helpers and original queue pressure helpers.
a=s.index("static unsigned m55_sched_bin(")
b=s.index("static unsigned m55_lifetime_class(",a)
policy=s[a:b]
test="#include <stdint.h>\n#include <stdbool.h>\n#include <assert.h>\n"+pure+policy+r"""
int main(void) {
    for(unsigned e=0;e<2;e++)
        for(unsigned t=0;t<2;t++)
            for(unsigned q=0;q<2;q++) {
                assert(m55_sf_chunk(2000,e,t,q)==(!e&&t&&q?3000:2000));
                assert(m55_sf_chunk(0,e,t,q)==0);
                assert(m55_sf_chunk(500,e,t,q)==500);
                assert(m55_sf_chunk(7000,e,t,q)==7000);
                assert(m55_sf_chunk(-1,e,t,q)==-1);
            }
    assert(m55_sched_deadline(20,3000000,9)==3000000);
    assert(m55_sched_deadline(20,3000000,10)==4500000);
    assert(m55_sched_deadline(20,3000000,14)==4500000);
    assert(m55_sched_deadline(20,3000000,15)==6000000);
    unsigned pos[16]={0};
    for(uint64_t b=0;b<1024;b++) {
        unsigned n=0;
        for(unsigned j=0;j<16;j++)
            if(m55_sf_select(b*16+j)) { ++n; ++pos[j]; }
        assert(n==1);
    }
    for(unsigned j=0;j<16;j++) assert(pos[j]==64);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"submission.c";exe=Path(td)/"submission"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-9]|2[0-6])")','mode.matches("([1-9]|1[0-9]|2[0-7])")')
replace('botwrecomp-V11.6-diag','botwrecomp-V11.7-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v11.6"','versionName = "0.6.4-beta-m55-v11.7"')
replace("versionCode = 121","versionCode = 122")
p.write_text(s)
print("PASS: V11.7 chunk override precedence, adaptive deadlines, matched recycle sampling and unchanged synchronization")
