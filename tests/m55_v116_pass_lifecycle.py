#!/usr/bin/env python3
"""V11.6: passive pass lifecycle, command acquisition and RT identity audit."""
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
        raise RuntimeError("Unexpected V11.6 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"25"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"26"))',text)
    if not n: raise RuntimeError("V11.6 missing mode 25 checks")
    return text
s=extend_mode(s)
replace('enabled=e && !strcmp(e,"25");','enabled=e && (!strcmp(e,"25") || !strcmp(e,"26"));')
replace('if(e && !strcmp(e,"25")) m55_pi_report();','if(e && (!strcmp(e,"25") || !strcmp(e,"26"))) m55_pi_report();')
helper=r"""
enum { LC_DIRTY0,LC_DIRTY1,LC_DIRTY2,LC_DIRTY3,
       LC_RT_SAME,LC_RT_CHANGED,LC_RT_FORCED,LC_RT_CANDIDATE,LC_RT_ACTIVE_CANDIDATE,
       LC_CMD_REUSE,LC_CMD_BEGIN,LC_CMD_NEW_POOL,LC_CMD_NEW_BUFFER,
       LC_CMD_RECYCLE,LC_CMD_SUB_NS,LC_CMD_BEGIN_NS,LC_CMD_REUSE_NS,
       LC_SUB_IDLE,LC_SUB_IDLE_NS,LC_SUB_CHUNK,LC_SUB_CHUNK_NS,
       LC_SUB_FLUSH,LC_SUB_FLUSH_NS,LC_END_OVERFLOW,LC_COUNT };
enum { LC_LINE_LIMIT=16384 };
static _Atomic uint64_t m55_lc_stats[LC_COUNT],m55_lc_end[LC_LINE_LIMIT];
static _Thread_local bool m55_lc_cmd_scope;
static inline bool m55_lc_on(void) {
#ifdef __ANDROID__
    static _Thread_local int enabled=-1;
    if(enabled<0) {
        const char *e=getenv("LARECOMP_M55_DIAG");
        enabled=e && !strcmp(e,"26");
    }
    return enabled;
#else
    return false;
#endif
}
static inline void m55_lc_add(unsigned k,uint64_t n) {
    atomic_fetch_add_explicit(&m55_lc_stats[k],n,memory_order_relaxed);
}
static inline void m55_lc_dirty(unsigned k) {
    if(m55_lc_on()) m55_lc_add(LC_DIRTY0+k,1);
}
static inline void m55_lc_end_note(int line) {
    if(!m55_lc_on()) return;
    if(line>=0 && line<LC_LINE_LIMIT)
        atomic_fetch_add_explicit(&m55_lc_end[line],1,memory_order_relaxed);
    else m55_lc_add(LC_END_OVERFLOW,1);
}
#ifdef __ANDROID__
static void m55_lc_report(void) {
    uint64_t v[LC_COUNT];
    for(unsigned i=0;i<LC_COUNT;i++)
        v[i]=atomic_exchange_explicit(&m55_lc_stats[i],0,memory_order_relaxed);
#define LC(i) ((unsigned long long)v[i])
    LOG("[M55 HORIZON PASS CAUSE] inplace %llu feedback %llu dropped_slot %llu rt_change %llu\n",
        LC(LC_DIRTY0),LC(LC_DIRTY1),LC(LC_DIRTY2),LC(LC_DIRTY3));
    LOG("[M55 HORIZON RT IDENTITY] same %llu changed %llu forced %llu candidate %llu active_candidate %llu\n",
        LC(LC_RT_SAME),LC(LC_RT_CHANGED),LC(LC_RT_FORCED),LC(LC_RT_CANDIDATE),LC(LC_RT_ACTIVE_CANDIDATE));
    LOG("[M55 HORIZON PASS COMMAND] reuse %llu begin %llu new_pool %llu new_buffer %llu recycle %llu sub_ns %llu begin_ns %llu reuse_ns %llu\n",
        LC(LC_CMD_REUSE),LC(LC_CMD_BEGIN),LC(LC_CMD_NEW_POOL),LC(LC_CMD_NEW_BUFFER),
        LC(LC_CMD_RECYCLE),LC(LC_CMD_SUB_NS),LC(LC_CMD_BEGIN_NS),LC(LC_CMD_REUSE_NS));
    LOG("[M55 HORIZON PASS SUBMIT DETAIL] no_call %llu no_call_ns %llu chunk %llu chunk_ns %llu flush %llu flush_ns %llu\n",
        LC(LC_SUB_IDLE),LC(LC_SUB_IDLE_NS),LC(LC_SUB_CHUNK),LC(LC_SUB_CHUNK_NS),LC(LC_SUB_FLUSH),LC(LC_SUB_FLUSH_NS));
    uint64_t total=v[LC_END_OVERFLOW];
    for(unsigned i=0;i<LC_LINE_LIMIT;i++) {
        if(!atomic_load_explicit(&m55_lc_end[i],memory_order_relaxed)) continue;
        uint64_t n=atomic_exchange_explicit(&m55_lc_end[i],0,memory_order_relaxed);
        if(n) LOG("[M55 HORIZON PASS END SITE] line %u calls %llu\n",i,(unsigned long long)n);
        total+=n;
    }
    LOG("[M55 HORIZON PASS END] calls %llu overflow %llu\n",(unsigned long long)total,LC(LC_END_OVERFLOW));
#undef LC
}
#endif
"""
replace("// Exactly one opening attempt in each block of 16; rotating position.",helper+"\n// Exactly one opening attempt in each block of 16; rotating position.")
# Count the original dirty conditions, not a newly inferred causal chain.
# The original increment, condition and assignment remain unchanged.
for i in range(4):
    old="prof_dirty["+str(i)+"]++;"
    replace(old,"(prof_dirty["+str(i)+"]++, m55_lc_dirty("+str(i)+"));")
replace("    if (prof && line < 4096) prof_end_line[line]++;",
        "    if (prof && line < 4096) prof_end_line[line]++;\n    m55_lc_end_note(line);")
# Split the existing sampled submission phase by calls actually made.
replace("    if(!p) return;\n    ++p->meta[!ok ? PIM_FAILED : p->had ? PIM_REOPEN : PIM_OPEN];",
        """    if(!p) return;
    if(m55_lc_on()) {
        unsigned k=p->meta[PIM_FLUSH] ? LC_SUB_FLUSH :
                   p->meta[PIM_CHUNK] ? LC_SUB_CHUNK : LC_SUB_IDLE;
        m55_lc_add(k,1);
        m55_lc_add(k+1,p->ns[PI_SUBMIT]);
    }
    ++p->meta[!ok ? PIM_FAILED : p->had ? PIM_REOPEN : PIM_OPEN];""")
replace("if(e && (!strcmp(e,\"25\") || !strcmp(e,\"26\"))) m55_pi_report();",
        "if(e && (!strcmp(e,\"25\") || !strcmp(e,\"26\"))) m55_pi_report();\n      if(e && !strcmp(e,\"26\")) m55_lc_report();")
# The comparison is only an audit. Retain raw comparison and the original
# forced restart and snapshot flush logic. Active views use full raw
# equality, including padding; inactive view differences are candidates.
identity=r"""
static bool m55_lc_rt_candidate(const RtState *a,const RtState *b) {
    if(a->ncolor!=b->ncolor || a->ncolor<0 || a->ncolor>8) return false;
    for(int i=0;i<a->ncolor;i++) {
        if(a->color[i]!=b->color[i]) return false;
        if(!a->color[i]) continue;
        if(a->has_cview[i]!=b->has_cview[i]) return false;
        if(a->has_cview[i] && memcmp(&a->cview[i],&b->cview[i],sizeof a->cview[i])) return false;
    }
    if(a->depth!=b->depth) return false;
    if(a->depth) {
        if(a->has_dview!=b->has_dview) return false;
        if(a->has_dview && memcmp(&a->dview,&b->dview,sizeof a->dview)) return false;
    }
    return true;
}
"""
replace("} RtState;","} RtState;\n"+identity)
replace("            if (always || memcmp(&prev, &st.rt, sizeof prev)) {",
        """            bool rt_change=always || memcmp(&prev, &st.rt, sizeof prev);
            if(m55_lc_on()) {
                m55_lc_add(always ? LC_RT_FORCED : rt_change ? LC_RT_CHANGED : LC_RT_SAME,1);
                if(rt_change && !always && m55_lc_rt_candidate(&prev,&st.rt)) {
                    m55_lc_add(LC_RT_CANDIDATE,1);
                    if(in_pass && !st.rt_dirty) m55_lc_add(LC_RT_ACTIVE_CANDIDATE,1);
                }
            }
            if (rt_change) {""")
# Sample direct vk_cmd calls from the selected opening only. Consume scope
# before sub() so any nested command call cannot pollute this measurement.
a=s.index("VkCommandBuffer vk_cmd(void) {")
b=s.index("\n}\n",a)+3
part=s[a:b]
old_part=part
def local(old,new):
    global part
    if part.count(old)!=1:
        raise RuntimeError("Unexpected V11.6 command anchor: "+old)
    part=part.replace(old,new,1)
local("    Sub *s = sub();",
      """    bool lc_sample=m55_lc_cmd_scope;
    if(lc_sample) m55_lc_cmd_scope=false;
    bool lc_recycle=lc_sample && subs[cur_sub].seq!=submit_seq+1;
    uint64_t lc_start=lc_sample ? SDL_GetTicksNS() : 0;
    Sub *s = sub();
    uint64_t lc_sub_end=lc_sample ? SDL_GetTicksNS() : 0;
    bool lc_begin=lc_sample && !s->main_begun;
    bool lc_pool=lc_begin && !s->cpool;
    bool lc_buffer=lc_begin && !s->main;""")
local("    return s->main;",
      """    if(lc_sample) {
        uint64_t lc_end=SDL_GetTicksNS();
        m55_lc_add(lc_begin ? LC_CMD_BEGIN : LC_CMD_REUSE,1);
        m55_lc_add(LC_CMD_RECYCLE,lc_recycle);
        m55_lc_add(LC_CMD_NEW_POOL,lc_pool);
        m55_lc_add(LC_CMD_NEW_BUFFER,lc_buffer);
        m55_lc_add(LC_CMD_SUB_NS,lc_sub_end-lc_start);
        m55_lc_add(lc_begin ? LC_CMD_BEGIN_NS : LC_CMD_REUSE_NS,lc_end-lc_sub_end);
    }
    return s->main;""")
s=s[:a]+part+s[b:]
replace("    st.rt_dirty = false;\n    VkCommandBuffer cb = vk_cmd();\n    m55_pi_step(pi,PI_CMD);",
        """    st.rt_dirty = false;
    bool lc_scope=pi && m55_lc_on();
    if(lc_scope) m55_lc_cmd_scope=true;
    VkCommandBuffer cb = vk_cmd();
    if(lc_scope) m55_lc_cmd_scope=false;
    m55_pi_step(pi,PI_CMD);""")
replace("[M55 V11.5] session diag","[M55 V11.6] session diag")
for x in ("if (in_pass && !st.rt_dirty) return;",
          "if (!in_pass) return;",
          "vk_end_rendering(vk_cmd());",
          "bool rt_change=always || memcmp(&prev, &st.rt, sizeof prev);",
          'snapshots_flush_fb_dirty("rt-change");',
          "begin_cb(s, &s->main, &s->main_begun);",
          "if (s->seq != submit_seq + 1)",
          "vk_wait_seq(s->seq);",
          "if (s->cpool) vkResetCommandPool(g_vk.dev, s->cpool, 0);",
          'if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);',
          "ca[i].loadOp = VK_ATTACHMENT_LOAD_OP_LOAD;",
          "ca[i].storeOp = VK_ATTACHMENT_STORE_OP_STORE;",
          "ca[drop].imageView = VK_NULL_HANDLE;",
          "pass_written = cleared_at_load;",
          "m55_pool_writable(slots[k].seq, done, pending)",
          'm55_fusion=diag && !strcmp(diag,"24") && vk_driver_is_turnip();',
          'm55_full_copy=diag && (!strcmp(diag,"22") || !strcmp(diag,"23")) && vk_driver_is_turnip();',
          'm55_success_cooldown=m55_full_copy && diag && !strcmp(diag,"23");',
          'offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;',
          "gpu_busy_total += ns;","q->out[k][1] = delivered;"):
    if x not in s: raise RuntimeError("V11.6 invariant missing: "+x)
if len(s.splitlines())>=16384: raise RuntimeError("V11.6 end-site table capacity")
# Host differential audit: real RtState declaration, synthetic opaque
# view payload; tests all active/inactive identity paths, not Vulkan.
end=s.index("} RtState;")+len("} RtState;")
start=s.rindex("typedef struct {",0,end)
decl=s[start:end]
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
typedef struct { unsigned value; } NvnTexture;
typedef struct { uint32_t words[8]; } NvnTextureView;
"""+decl+identity+r"""
int main(void) {
    NvnTexture t[2]={{0},{1}};
    RtState a={0},b={0};
    for(int i=0;i<=8;i++) {
        memset(&a,0,sizeof a);a.ncolor=i;
        if(i) a.color[0]=&t[0];
        a.depth=&t[0];
        b=a;
        assert(m55_lc_rt_candidate(&a,&b));
        b.dview.words[0]=1;
        assert(m55_lc_rt_candidate(&a,&b));
        b.has_dview=1;
        assert(!m55_lc_rt_candidate(&a,&b));
        a.has_dview=1;
        assert(!m55_lc_rt_candidate(&a,&b));
        b=a;b.depth=&t[1];
        assert(!m55_lc_rt_candidate(&a,&b));
        if(i) {
            b=a;b.cview[0].words[3]=1;
            assert(m55_lc_rt_candidate(&a,&b));
            b.has_cview[0]=1;
            assert(!m55_lc_rt_candidate(&a,&b));
            a.has_cview[0]=1;
            assert(!m55_lc_rt_candidate(&a,&b));
            b=a;b.color[0]=&t[1];
            assert(!m55_lc_rt_candidate(&a,&b));
            b=a;b.color[0]=NULL;
            assert(!m55_lc_rt_candidate(&a,&b));
        }
        b=a;b.ncolor=i==8 ? 7 : i+1;
        assert(!m55_lc_rt_candidate(&a,&b));
    }
    a.ncolor=b.ncolor=9;
    assert(!m55_lc_rt_candidate(&a,&b));
    a.ncolor=b.ncolor=-1;
    assert(!m55_lc_rt_candidate(&a,&b));
    a=(RtState){0};a.ncolor=8;b=a;
    for(unsigned i=0;i<8;i++) {
        b.has_cview[i]=1;b.cview[i].words[0]=i+1;
    }
    assert(m55_lc_rt_candidate(&a,&b));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"identity.c";exe=Path(td)/"identity"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-9]|2[0-5])")','mode.matches("([1-9]|1[0-9]|2[0-6])")')
replace('botwrecomp-V11.5-diag','botwrecomp-V11.6-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v11.5"','versionName = "0.6.4-beta-m55-v11.6"')
replace("versionCode = 120","versionCode = 121")
p.write_text(s)
print("PASS: V11.6 passive lifecycle causes, RT identity audit, sampled command acquisition and unchanged rendering policy")
