#!/usr/bin/env python3
"""V12.6: exact CPU key memoization, separate vertex and pipeline hash trials."""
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
        raise RuntimeError("Unexpected V12.6 anchor: "+old)
    s=s.replace(old,new,1)

# Both new modes inherit DIAG36, not DIAG37 state updates or DIAG35 offsets.
for first,var,tail in (
    (28,"d",";"),(28,"mode",") {"),(30,"mode"," &&"),(31,"mode",") {"),
):
    prefix = "q=d && (" if var=="d" else ("return mode && (" if first==30 else "if(mode && (")
    expr=lambda last:" || ".join('!strcmp('+var+',"'+str(i)+'")' for i in range(first,last+1))
    once(prefix+expr(37)+")"+tail,prefix+expr(39)+")"+tail)
once('if(!strcmp(mode,"32") || !strcmp(mode,"35") || !strcmp(mode,"36") || !strcmp(mode,"37")) return 3000;',
     'if(!strcmp(mode,"32") || !strcmp(mode,"35") || !strcmp(mode,"36") || !strcmp(mode,"37") || !strcmp(mode,"38") || !strcmp(mode,"39")) return 3000;')
once('why="M55 experimental upstream in-place (DIAG30-37)";','why="M55 experimental upstream in-place (DIAG30-39)";')
once('[M55 V12.5] diag %s optional_chunk_us','[M55 V12.6] diag %s optional_chunk_us')
old='(!strcmp(mode,"36") || !strcmp(mode,"37"))'
new='(!strcmp(mode,"36") || !strcmp(mode,"37") || !strcmp(mode,"38") || !strcmp(mode,"39"))'
assert s.count(old)==2
s=s.replace(old,new)
# The old vertex classification reads only the format low byte, not
# resource contents. Retain the exact input bytes and count; no pointer
# identity or assumption about state invalidation. All other key fields
# (including live render target formats) are still computed normally.
vertex=r"""
typedef struct {
    uint32_t attrib[16];
    uint8_t kind[16];
    int count;
    bool valid;
} M55VertexKindMemo;
static void m55_v126_vertex_kinds(M55VertexKindMemo *m,const uint32_t *attrib,int n,uint8_t *out) {
    if(n<0 || n>16) {
        for(int i=0;i<n;i++) out[i]=(uint8_t)attr_kind(attrib[i]&0xff);
        return;
    }
    size_t bytes=(size_t)n*sizeof *attrib;
    if(!m->valid || m->count!=n || memcmp(m->attrib,attrib,bytes)) {
        for(int i=0;i<n;i++) m->kind[i]=(uint8_t)attr_kind(attrib[i]&0xff);
        memcpy(m->attrib,attrib,bytes);
        m->count=n;
        m->valid=true;
    }
    memcpy(out,m->kind,(size_t)n);
}
"""
# Retain original single previous hash cache; memoize only its misses.
# Index selection is a hint, not a key: exact entire byte comparison
# gates reuse. Hash and its zero remap remain identical to original.
pipe=r"""
typedef struct { PipeKey key; uint64_t hash; } M55PipeHashMemo;
static uint64_t m55_v126_pipe_hash(M55PipeHashMemo memo[4],const PipeKey *k) {
    uintptr_t p=(uintptr_t)k->prog;
    unsigned slot=(unsigned)((p>>4)^(p>>11)^k->topo_class^
                      ((unsigned)k->blend_on<<1)^k->write_mask[0]^
                      (unsigned)k->color[0]^k->prim_restart)&3u;
    M55PipeHashMemo *e=&memo[slot];
    if(e->hash && !memcmp(&e->key,k,sizeof *k)) return e->hash;
    uint64_t h=hash_words(0xcbf29ce484222325ull,k,sizeof *k);
    if(!h) h=1;
    memcpy(&e->key,k,sizeof *k);
    e->hash=h;
    return h;
}
"""
once("static void draw_(CmdRec *r, bool indexed) {",
     "#ifdef __ANDROID__\n"+vertex+pipe+r"""
static int m55_v126_key_mode(void) {
    static int mode=-1;
    if(mode<0) {
        const char *d=getenv("LARECOMP_M55_DIAG");
        mode=d && vk_driver_is_turnip() ? (!strcmp(d,"38") ? 1 : !strcmp(d,"39") ? 2 : 0) : 0;
        if(d && (!strcmp(d,"38") || !strcmp(d,"39")))
            LOG("[M55 V12.6 KEYS] vertex_memo %d pipeline_hash_memo %d\n",mode==1,mode==2);
    }
    return mode;
}
#endif
static void draw_(CmdRec *r, bool indexed) {""")
once("    for (int i = 0; i < st.nattrib; i++) vkey.attr_kind[i] = (uint8_t)attr_kind(st.attrib[i] & 0xFF);",
r"""#ifdef __ANDROID__
    const int m55_key_mode=m55_v126_key_mode();
    _Static_assert(sizeof st.attrib[0]==sizeof(uint32_t) && sizeof st.attrib>=16*sizeof(uint32_t) &&
                   sizeof vkey.attr_kind>=16,"vertex classification layout");
    if(m55_key_mode==1 && st.nattrib>=0 && st.nattrib<=16) {
        static M55VertexKindMemo memo;
        m55_v126_vertex_kinds(&memo,st.attrib,st.nattrib,vkey.attr_kind);
    } else
#endif
    for (int i = 0; i < st.nattrib; i++) vkey.attr_kind[i] = (uint8_t)attr_kind(st.attrib[i] & 0xFF);""")
once("            ph = hash_words(0xcbf29ce484222325ull, &k, sizeof k);",
r"""            if(m55_key_mode==2) {
                static M55PipeHashMemo memo[4];
                ph=m55_v126_pipe_hash(memo,&k);
            } else
                ph = hash_words(0xcbf29ce484222325ull, &k, sizeof k);""")
for anchor in (
    'enabled=mode && !strcmp(mode,"37") && vk_driver_is_turnip();',
    'm55_collect_offsets=mode && !strcmp(mode,"35") && vk_driver_is_turnip();',
    'for (int i = 0; i < st.rt.ncolor; i++) if (st.rt.color[i]) fkey.rt_kind[i] = (uint8_t)rt_kind_key(rt_format(i));',
    'if (last_ph && !memcmp(&k, &last_k, sizeof k)) ph = last_ph;',
    'last_k = k, last_ph = ph;',
    'VkObjectEntry *entry = vk_object_slot(&pipe_cache, ph);',
    'if (hit && memcmp(&k, &last_pipeline->k, sizeof k))',
    'if (in_pass && !st.rt_dirty) return;',
    'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;',
):
    assert anchor in s,anchor
# Extract actual original classification and hash implementation; verify
# both new helpers on exhaustive format values and deterministic key
# changes (including bytes not used by the slot selector).
def extract(name):
    a=s.index(name)
    z=s.index("\n}",a)+2
    return s[a:z]
test=r"""
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
typedef struct {
    void *prog;
    uint32_t color[8];
    uint8_t topo_class,blend_on,write_mask[8],prim_restart;
    uint8_t other[648];
} PipeKey;
"""+extract("static int attr_kind(uint32_t fmt) {")+"\n"+extract("static uint64_t hash_words(uint64_t h, const void *p, size_t n) {")+"\n"+vertex+pipe+r"""
static uint32_t rng=182431u;
static unsigned rnd(void) {rng=rng*1664525u+1013904223u;return rng>>8;}
int main(void) {
    M55VertexKindMemo v={0};
    uint32_t attr[16]={0};
    uint8_t a[32],b[32];
    for(unsigned round=0;round<4096;round++) {
        int n=(int)(round%17);
        for(int i=0;i<n;i++) attr[i]=(rnd()<<8)|((round+i)&255u);
        for(int repeat=0;repeat<3;repeat++) {
            memset(a,0,sizeof a);memset(b,0,sizeof b);
            for(int i=0;i<n;i++) a[i]=(uint8_t)attr_kind(attr[i]&255u);
            m55_v126_vertex_kinds(&v,attr,n,b);
            assert(!memcmp(a,b,sizeof a));
            if(n && repeat==1) attr[n-1]^=1;
        }
    }
    M55PipeHashMemo m[4]={0};
    PipeKey k[8];
    memset(k,0,sizeof k);
    for(unsigned i=0;i<8;i++) {
        k[i].topo_class=(uint8_t)i;
        k[i].color[0]=i*3u;
        k[i].other[0]=(uint8_t)i;
    }
    for(unsigned round=0;round<8192;round++) {
        unsigned i=rnd()%8;
        if(round%5==0) k[i].other[rnd()%sizeof k[i].other]^=(uint8_t)(rnd()|1);
        if(round%13==0) k[i].write_mask[0]^=1;
        uint64_t h=hash_words(0xcbf29ce484222325ull,&k[i],sizeof k[i]);
        assert(m55_v126_pipe_hash(m,&k[i])==(h?h:1));
        assert(m55_v126_pipe_hash(m,&k[i])==(h?h:1));
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"v126.c";exe=Path(td)/"v126"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v12.5"','versionName = "0.6.4-beta-m55-v12.6"')
once("versionCode = 130","versionCode = 131")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|[12][0-9]|3[0-7])")','mode.matches("([1-9]|[12][0-9]|3[0-9])")')
once("botwrecomp-V12.5-diag","botwrecomp-V12.6-diag")
p.write_text(s)
print("PASS: V12.6 exact vertex classification and pipeline hash memoization, original key/hash semantics retained")
