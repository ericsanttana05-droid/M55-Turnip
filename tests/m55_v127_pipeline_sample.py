#!/usr/bin/env python3
"""V12.7: isolated sampled pipeline decision and hash-cache diagnostics."""
from pathlib import Path
import subprocess
import tempfile
import sys

root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def once(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("Unexpected V12.7 anchor: "+old)
    s=s.replace(old,new,1)

# DIAG40 is DIAG39 with sampled diagnostics only. No new cache capacity.
for first,var,tail in (
    (28,"d",";"),(28,"mode",") {"),(30,"mode"," &&"),(31,"mode",") {"),
):
    prefix="q=d && (" if var=="d" else ("return mode && (" if first==30 else "if(mode && (")
    expr=lambda last:" || ".join('!strcmp('+var+',"'+str(i)+'")' for i in range(first,last+1))
    once(prefix+expr(39)+")"+tail,prefix+expr(40)+")"+tail)
once('if(!strcmp(mode,"32") || !strcmp(mode,"35") || !strcmp(mode,"36") || !strcmp(mode,"37") || !strcmp(mode,"38") || !strcmp(mode,"39")) return 3000;',
     'if(!strcmp(mode,"32") || !strcmp(mode,"35") || !strcmp(mode,"36") || !strcmp(mode,"37") || !strcmp(mode,"38") || !strcmp(mode,"39") || !strcmp(mode,"40")) return 3000;')
once('why="M55 experimental upstream in-place (DIAG30-39)";','why="M55 experimental upstream in-place (DIAG30-40)";')
once('[M55 V12.6] diag %s optional_chunk_us','[M55 V12.7] diag %s optional_chunk_us')
old='(!strcmp(mode,"36") || !strcmp(mode,"37") || !strcmp(mode,"38") || !strcmp(mode,"39"))'
assert s.count(old)==2
s=s.replace(old,old[:-1]+' || !strcmp(mode,"40"))')
once('(!strcmp(d,"38") ? 1 : !strcmp(d,"39") ? 2 : 0)',
     '(!strcmp(d,"38") ? 1 : !strcmp(d,"39") ? 2 : !strcmp(d,"40") ? 3 : 0)')
once('if(d && (!strcmp(d,"38") || !strcmp(d,"39")))\n            LOG("[M55 V12.6 KEYS] vertex_memo %d pipeline_hash_memo %d\\n",mode==1,mode==2);',
     '''if(d && (!strcmp(d,"38") || !strcmp(d,"39") || !strcmp(d,"40")))
            LOG("[M55 V12.6 KEYS] vertex_memo %d pipeline_hash_memo %d\\n",mode==1,mode>=2);
        if(mode==3) LOG("[M55 V12.7 PIPE] sampled diagnostic 1/64 expected, four memo entries\\n");''')

# Cumulative atomics, never take a lock or reset render-thread counters
# from the stats reader. Samples can straddle a stats snapshot; analyze
# differences over several reports, not an individual short interval.
report=r"""
#ifdef __ANDROID__
enum { P127_REUSE,P127_LAST,P127_MEMO,P127_REHASH,P127_OBJHIT,
       P127_KEY_NS,P127_HASH_NS,P127_LOOKUP_NS,P127_N };
static _Atomic uint64_t m55_p127[P127_N];
static inline void m55_p127_add(unsigned i,uint64_t v) {
    atomic_fetch_add_explicit(&m55_p127[i],v,memory_order_relaxed);
}
static void m55_p127_report(void) {
    uint64_t v[P127_N];
    for(unsigned i=0;i<P127_N;i++)
        v[i]=atomic_load_explicit(&m55_p127[i],memory_order_relaxed);
    uint64_t total=v[P127_REUSE]+v[P127_LAST]+v[P127_MEMO]+v[P127_REHASH];
    if(!total) return;
    LOG("[M55 V12.7 PIPE] cumulative reuse %llu last_hash %llu memo_hit %llu rehash %llu object_hit %llu key_ns %llu hash_ns %llu lookup_ns %llu\n",
        (unsigned long long)v[P127_REUSE],(unsigned long long)v[P127_LAST],
        (unsigned long long)v[P127_MEMO],(unsigned long long)v[P127_REHASH],
        (unsigned long long)v[P127_OBJHIT],(unsigned long long)v[P127_KEY_NS],
        (unsigned long long)v[P127_HASH_NS],(unsigned long long)v[P127_LOOKUP_NS]);
}
#endif
"""
once("const char *renderer_stats(void) {",report+"\nconst char *renderer_stats(void) {")
once("    return stats_text;","#ifdef __ANDROID__\n    m55_p127_report();\n#endif\n    return stats_text;")

# Generate the measured helper from the exact V12.6 helper. On sampled
# calls only, it exposes whether the existing comparison found a hit.
a=s.index("static uint64_t m55_v126_pipe_hash(")
z=s.index("\n}",a)+2
legacy=s[a:z]
measured=legacy.replace("m55_v126_pipe_hash(M55PipeHashMemo memo[4],const PipeKey *k)",
                        "m55_v127_pipe_hash(M55PipeHashMemo memo[4],const PipeKey *k,bool *hit)")
measured=measured.replace("    if(e->hash && !memcmp(&e->key,k,sizeof *k)) return e->hash;",
    "    *hit=e->hash && !memcmp(&e->key,k,sizeof *k);\n    if(*hit) return e->hash;")
assert measured!=legacy and "if(*hit)" in measured
once(legacy,legacy+"\n"+measured)
# High bits of a deterministic LCG reduce fixed-stride aliasing with
# recurring draw patterns. No timer reads on unsampled decisions.
sample=r"""
static inline bool m55_p127_sample(uint32_t *rng) {
    *rng=*rng*1664525u+1013904223u;
    return (*rng>>26)==0;
}
"""
once("static int m55_v126_key_mode(void) {",sample+"\nstatic int m55_v126_key_mode(void) {")
once("    Pipe *pp = hit ? last_pipeline : NULL;\n    if (!hit || verify) {",
r"""    Pipe *pp = hit ? last_pipeline : NULL;
#ifdef __ANDROID__
    static _Thread_local uint32_t p127_rng=0x5ac9123u;
    const bool p127_sample=m55_key_mode==3 && m55_p127_sample(&p127_rng);
    if(p127_sample && hit && !verify) m55_p127_add(P127_REUSE,1);
    uint64_t p127_key_t=p127_sample && (!hit || verify) ? SDL_GetTicksNS() : 0;
#endif
    if (!hit || verify) {""")
once("        uint64_t ph;\n        if (last_ph && !memcmp(&k, &last_k, sizeof k)) ph = last_ph;\n        else {",
r"""        uint64_t ph;
        unsigned p127_kind=P127_LAST;
        uint64_t p127_hash_t=p127_sample ? SDL_GetTicksNS() : 0;
        if(p127_sample) m55_p127_add(P127_KEY_NS,p127_hash_t-p127_key_t);
        if (last_ph && !memcmp(&k, &last_k, sizeof k)) ph = last_ph;
        else {""")
once("""            if(m55_key_mode==2) {
                static M55PipeHashMemo memo[4];
                ph=m55_v126_pipe_hash(memo,&k);
            } else
                ph = hash_words(0xcbf29ce484222325ull, &k, sizeof k);""",
r"""            if(m55_key_mode==2 || m55_key_mode==3) {
                static M55PipeHashMemo memo[4];
                if(p127_sample) {
                    bool memo_hit;
                    ph=m55_v127_pipe_hash(memo,&k,&memo_hit);
                    p127_kind=memo_hit ? P127_MEMO : P127_REHASH;
                } else
                    ph=m55_v126_pipe_hash(memo,&k);
            } else
                ph = hash_words(0xcbf29ce484222325ull, &k, sizeof k);""")
once("""        VkObjectEntry *entry = vk_object_slot(&pipe_cache, ph);
        pp = entry->object;
#ifdef __ANDROID__
        if (pp && pp->prewarmed""",
r"""#ifdef __ANDROID__
        uint64_t p127_lookup_t=p127_sample ? SDL_GetTicksNS() : 0;
        if(p127_sample) m55_p127_add(P127_HASH_NS,p127_lookup_t-p127_hash_t);
#endif
        VkObjectEntry *entry = vk_object_slot(&pipe_cache, ph);
        pp = entry->object;
#ifdef __ANDROID__
        if(p127_sample) {
            uint64_t end=SDL_GetTicksNS();
            m55_p127_add(P127_LOOKUP_NS,end-p127_lookup_t);
            if(pp) m55_p127_add(P127_OBJHIT,1);
            m55_p127_add(p127_kind,1);
        }
        if (pp && pp->prewarmed""")
# Preserve the previous comparison, lifetime, eviction and sync policies.
for anchor in (
    'enabled=mode && !strcmp(mode,"37") && vk_driver_is_turnip();',
    'm55_collect_offsets=mode && !strcmp(mode,"35") && vk_driver_is_turnip();',
    'last_k = k, last_ph = ph;',
    'if (hit && memcmp(&k, &last_pipeline->k, sizeof k))',
    'if (in_pass && !st.rt_dirty) return;',
    'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;',
):
    assert anchor in s,anchor

# Host differential test: same slot state and result for measured/unmeasured
# calls, including collisions, changed bytes and cold entries.
def extract(name):
    a=s.index(name)
    return s[a:s.index("\n}",a)+2]
test=r"""
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
typedef struct {
    void *prog;
    uint32_t color[8],write_mask[8];
    uint8_t topo_class,blend_on,prim_restart;
    uint8_t other[648];
} PipeKey;
typedef struct { PipeKey key; uint64_t hash; } M55PipeHashMemo;
"""+extract("static uint64_t hash_words(uint64_t h, const void *p, size_t n) {")+"\n"+legacy+"\n"+measured+"\n"+sample+r"""
int main(void) {
    M55PipeHashMemo a[4]={0},b[4]={0};
    PipeKey keys[9];
    memset(keys,0,sizeof keys);
    uint32_t r=0x12127123u, sampler=0x5ac9123u;
    unsigned hits=0,misses=0,samples=0;
    for(unsigned i=0;i<9;i++) {
        keys[i].color[0]=i*3;
        keys[i].other[0]=(uint8_t)i;
    }
    for(unsigned i=0;i<65536;i++) {
        r=r*1664525u+1013904223u;
        PipeKey *k=&keys[(r>>16)%9];
        if(i%5==0) k->other[(r>>8)%sizeof k->other]^=(uint8_t)(r|1);
        bool hit;
        uint64_t x=m55_v126_pipe_hash(a,k);
        uint64_t y=m55_v127_pipe_hash(b,k,&hit);
        uint64_t h=hash_words(0xcbf29ce484222325ull,k,sizeof *k);
        assert(x==y && y==(h?h:1));
        assert(!memcmp(a,b,sizeof a));
        if(hit) hits++; else misses++;
        if(m55_p127_sample(&sampler)) samples++;
    }
    assert(hits && misses);
    assert(samples>800 && samples<1250);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"v127.c";exe=Path(td)/"v127"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v12.6"','versionName = "0.6.4-beta-m55-v12.7"')
once("versionCode = 131","versionCode = 132")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|[12][0-9]|3[0-9])")','mode.matches("([1-9]|[12][0-9]|3[0-9]|40)")')
once("botwrecomp-V12.6-diag","botwrecomp-V12.7-diag")
p.write_text(s)
print("PASS: V12.7 sampled pipeline diagnostics, 65536 differential hash/state comparisons")
