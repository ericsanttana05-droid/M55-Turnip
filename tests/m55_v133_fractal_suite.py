#!/usr/bin/env python3
"""V13.3: integrated Fractal-inspired Turnip efficiency, independent implementation."""
from pathlib import Path
import sys, subprocess, tempfile

root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def once(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("V13.3 unexpected anchor: "+old)
    s=s.replace(old,new,1)

policy=r"""
#ifdef __ANDROID__
// Immutable per process; atomic cache permits worker and render callers.
// Explicit 0 restores V13.2 policies. Other drivers retain their policies.
static bool m55_fractal_suite(void) {
    static _Atomic int cached=-1;
    int v=atomic_load_explicit(&cached,memory_order_relaxed);
    if(v<0) {
        extern bool vk_driver_is_turnip(void);
        const char *e=getenv("LARECOMP_M55_FRACTAL");
        v=vk_driver_is_turnip() && (!e || !strcmp(e,"1"));
        atomic_store_explicit(&cached,v,memory_order_relaxed);
    }
    return v!=0;
}
#endif
"""
once("static _Atomic uint64_t sw_submitted;",
     "static _Atomic uint64_t sw_submitted;\n"+policy)
# Shader compiler competition: retain original explicit override and queues.
worker=r"""
static int m55_compile_limit(int n,long ram_mb) {
    int cap=ram_mb>0 && ram_mb<6144 ? 1 : 2;
    return n<cap ? n : cap;
}
"""
once("static void start_workers(void) {","#ifdef __ANDROID__\n"+worker+"#endif\nstatic void start_workers(void) {")
once("    if (n > 4) n = 4;  // leave CPU capacity for the game and Vulkan translation",
r"""    if (n > 4) n = 4;  // leave CPU capacity for the game and Vulkan translation
    if(m55_fractal_suite()) {
        extern bool vk_low_ram_auto(long *total_mb);
        long ram_mb=0;
        vk_low_ram_auto(&ram_mb);
        n=m55_compile_limit(n,ram_mb);
    }""")
once("    if (n > 16) n = 16;\n    for (int i = 0; i < n; i++) {",
r"""    if (n > 16) n = 16;
#ifdef __ANDROID__
    LOG("[M55 V13.3 FRACTAL] compile workers %d override %d suite %d\n",n,workers!=NULL,m55_fractal_suite());
#endif
    for (int i = 0; i < n; i++) {""")
# The existing upload-only command buffer already retains an ALL_COMMANDS
# source, WAR ordering, and full publication at its end. No new reordering.
once('        narrow = e && atoi(e) != 0;  // experimental: no repeatable frame-time benefit established yet',
     '        narrow = e ? atoi(e) != 0 : m55_fractal_suite();\n        LOG("[M55 V13.3 FRACTAL] narrow upload barrier %d\\n",narrow);')
# Coalesce only adjacent equal-direction intervals inside one EXISTING copy
# command, different buffer handles. Do not sort, move, drop, or combine
# across commands. Zero sizes retain the existing fallback and diagnostics.
copies=r"""
static uint32_t m55_copy_merge(const VkBufferCopy *in,uint32_t n,VkBufferCopy *out) {
    uint32_t k=0;
    for(uint32_t i=0;i<n;i++) {
        VkBufferCopy b=in[i];
        if(!b.size) return n;
        if(k) {
            VkBufferCopy *a=&out[k-1];
            if(a->srcOffset<=UINT64_MAX-a->size &&
               a->dstOffset<=UINT64_MAX-a->size &&
               a->size<=UINT64_MAX-b.size &&
               a->srcOffset+a->size==b.srcOffset &&
               a->dstOffset+a->size==b.dstOffset &&
               b.srcOffset<=UINT64_MAX-b.size &&
               b.dstOffset<=UINT64_MAX-b.size) {
                a->size+=b.size;
                continue;
            }
        }
        out[k++]=b;
    }
    return k;
}
"""
anchor="static void copy_buffer_(VkCommandBuffer cb, VkBuffer src, VkBuffer dst, uint32_t n, const VkBufferCopy *regions, int line) {"
once(anchor,"#ifdef __ANDROID__\n"+copies+"#endif\n"+anchor+r"""
#ifdef __ANDROID__
    if(n>1 && n<=32 && src!=dst && m55_fractal_suite()) {
        VkBufferCopy compact[32];
        uint32_t k=m55_copy_merge(regions,n,compact);
        if(k<n) {
            vkCmdCopyBuffer(cb,src,dst,k,compact);
            return;
        }
    }
#endif""")
# DIAG39: retain exact key bytes and original FNV hash. Increase only
# the CPU memo's capacity; use the previous implementation for DIAG40
# profiling and when the suite is off. No Vulkan pipeline lifetime changes.
a=s.index("static uint64_t m55_v126_pipe_hash(")
z=s.index("\n}",a)+2
old=s[a:z]
expanded=old.replace("m55_v126_pipe_hash(M55PipeHashMemo memo[4]","m55_v133_pipe_hash(M55PipeHashMemo memo[16]").replace(")&3u;",")&15u;")
assert "memo[16]" in expanded and "&15u;" in expanded
once(old,old+"\n"+expanded)
once("    if(m55_key_mode==1 && st.nattrib>=0 && st.nattrib<=16) {",
     "    const bool m55_combined=m55_key_mode==2 && m55_fractal_suite();\n    if((m55_key_mode==1 || m55_combined) && st.nattrib>=0 && st.nattrib<=16) {")
once("                } else\n                    ph=m55_v126_pipe_hash(memo,&k);",
r"""                } else if(m55_combined) {
                    static M55PipeHashMemo extended[16];
                    ph=m55_v133_pipe_hash(extended,&k);
                } else
                    ph=m55_v126_pipe_hash(memo,&k);""")
# Verify actual code context and critical existing synchronization.
for anchor in (
    "if (k) vkCmdCopyBuffer(cb, src, dst, k, kept);",
    "vkCmdCopyBuffer(cb, src, dst, n, regions);",
    "upload_begin_barrier(s->upload);",
    ".srcStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT,",
    "vkWaitForFences(g_vk.dev, 1, &seq_fence[want % SEQ_FENCES]",
    "vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence)",
    "seq_thread_broken = true;\n            pthread_cond_broadcast(&done_cv);",
    "if (last_ph && !memcmp(&k, &last_k, sizeof k)) ph = last_ph;",
    "VkObjectEntry *entry = vk_object_slot(&pipe_cache, ph);",
    "if (hit && memcmp(&k, &last_pipeline->k, sizeof k))",
    "pthread_mutex_unlock(&translate_lock);",
):
    assert anchor in s,anchor

def extract(name):
    a=s.index(name)
    return s[a:s.index("\n}",a)+2]
test=r"""
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
typedef struct {uint64_t srcOffset,dstOffset,size;} VkBufferCopy;
typedef struct {
    void *prog;
    uint32_t color[8],write_mask[8];
    uint8_t topo_class,blend_on,prim_restart;
    uint8_t other[648];
} PipeKey;
typedef struct {PipeKey key;uint64_t hash;} M55PipeHashMemo;
"""+worker+copies+extract("static uint64_t hash_words(uint64_t h, const void *p, size_t n) {")+"\n"+old+"\n"+expanded+r"""
static uint32_t rng=0x133cafeu;
static uint32_t rnd(void) {rng=rng*1664525u+1013904223u;return rng>>8;}
static void apply(const VkBufferCopy *c,uint32_t n,const uint8_t *src,uint8_t *dst) {
    for(uint32_t i=0;i<n;i++) memcpy(dst+c[i].dstOffset,src+c[i].srcOffset,c[i].size);
}
int main(void) {
    assert(m55_compile_limit(4,4096)==1);
    assert(m55_compile_limit(4,6144)==2);
    assert(m55_compile_limit(1,8192)==1);
    assert(m55_compile_limit(4,0)==2);
    M55PipeHashMemo legacy[4]={0},extended[16]={0};
    PipeKey keys[32]={0};
    for(unsigned i=0;i<32;i++) {keys[i].color[0]=i;keys[i].other[0]=(uint8_t)i;}
    for(unsigned i=0;i<65536;i++) {
        PipeKey *k=&keys[rnd()%32];
        if(i%7==0) k->other[rnd()%sizeof k->other]^=(uint8_t)(rnd()|1);
        uint64_t h=hash_words(0xcbf29ce484222325ull,k,sizeof *k);
        assert(m55_v126_pipe_hash(legacy,k)==(h?h:1));
        assert(m55_v133_pipe_hash(extended,k)==(h?h:1));
    }
    uint8_t src[1024],a[1024],b[1024];
    for(unsigned i=0;i<1024;i++) src[i]=(uint8_t)rnd();
    unsigned merges=0;
    for(unsigned t=0;t<16384;t++) {
        VkBufferCopy in[32],out[32];uint32_t n=1+rnd()%32;
        uint64_t so=0,doff=0;
        for(unsigned i=0;i<n;i++) {
            uint64_t size=4*(1+rnd()%4);
            if(i && rnd()%3==0) so+=4;
            if(i && rnd()%3==0) doff+=4;
            in[i]=(VkBufferCopy){so,doff,size};so+=size;doff+=size;
        }
        memset(a,0,sizeof a);memset(b,0,sizeof b);
        uint32_t k=m55_copy_merge(in,n,out);
        assert(k>0 && k<=n);
        apply(in,n,src,a);apply(out,k,src,b);
        assert(!memcmp(a,b,sizeof a));
        uint64_t bytes=0,bytes2=0;
        for(unsigned i=0;i<n;i++) bytes+=in[i].size;
        for(unsigned i=0;i<k;i++) bytes2+=out[i].size;
        assert(bytes==bytes2);
        merges+=n-k;
    }
    assert(merges>0);
    VkBufferCopy edge[2]={{UINT64_MAX-3,0,4},{0,4,4}},out[2];
    assert(m55_copy_merge(edge,2,out)==2);
    edge[0]=(VkBufferCopy){0,0,0};
    assert(m55_copy_merge(edge,2,out)==2);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"fractal.c";exe=Path(td)/"fractal"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
# Keep the existing reusable-buffer policy; bound the hint from huge
# one-off lists so later small lists do not request uncacheable buffers.
p=root/"runtime/nvn/vulkan/async.c"
s=p.read_text()
once("        snap_hint = need + need / 4;",
r"""        const char *suite=getenv("LARECOMP_M55_FRACTAL");
        extern bool vk_driver_is_turnip(void);
        if(vk_driver_is_turnip() && (!suite || !strcmp(suite,"1"))) {
            size_t capped=need>SNAP_KEEP_MAX ? SNAP_KEEP_MAX : need;
            size_t hinted=capped+capped/4;
            snap_hint=hinted>SNAP_KEEP_MAX ? SNAP_KEEP_MAX : hinted;
        } else snap_hint = need + need / 4;""")
assert "snap_buf_put(r.p);" in s and "snap_add(s, handle, 0);" in s
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v13.2"','versionName = "0.6.4-beta-m55-v13.3"')
once("versionCode = 134","versionCode = 135")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once("botwrecomp-V13.2-diag","botwrecomp-V13.3-diag")
# User's launcher accepts a single variable. An explicit suite-only
# preset carries DIAG39 internally, preserving the prior render mode.
once('            String env = getIntent() != null ? getIntent().getStringExtra("env") : null;',
r"""            String env = getIntent() != null ? getIntent().getStringExtra("env") : null;
            if (env != null && (env.trim().equals("LARECOMP_M55_FRACTAL=0") ||
                                env.trim().equals("LARECOMP_M55_FRACTAL=1")))
                env = "LARECOMP_M55_DIAG=39," + env.trim();""")
p.write_text(s)
print("PASS: V13.3 compile limit, 65536 exact hash comparisons, 16384 copy layouts; prior synchronization anchors retained")
