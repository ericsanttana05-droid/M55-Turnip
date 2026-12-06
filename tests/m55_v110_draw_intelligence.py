#!/usr/bin/env python3
"""V11.0: sparse draw preparation and descriptor subphase diagnostics."""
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
        raise RuntimeError("Unexpected V11.0 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"19"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"20"))',text)
    if not n: raise RuntimeError("V11.0 missing mode 19 checks")
    return text
s=extend_mode(s)
# Preserve exact hashing arithmetic, cache and offset code; only add timers
# around the hash and independently sampled draw/set subphases.
hash_start='        uint64_t h1 = (uint64_t)(uintptr_t)layout * 0x9E3779B97F4A7C15ull'
hash_end='#undef DS_MIX'
cache_start='        static struct { M55SetKey keys[2]; VkDescriptorSet ds[2]; } cache[4096];'
cache_end='        cache[slot].ds[0] = ds;'
def block(text,a,b):
    if text.count(a)!=1 or text.count(b)!=1: raise RuntimeError("Unexpected block: "+a)
    i=text.index(a);j=text.index(b,i)+len(b)
    return text[i:j]
original_hash=block(s,hash_start,hash_end)
original_cache=block(s,cache_start,cache_end)
replace("    uint64_t offset_attempt,offset_single,offset_audits,offset_audit_bad,offset_audit_ns;",
        """    uint64_t offset_attempt,offset_single,offset_audits,offset_audit_bad,offset_audit_ns;
    uint64_t detail_ns[14],detail_calls[14],detail_draws,detail_sets,detail_pre_complete,detail_pre_early;""")
helper=r"""
// One call per block of 16 within the already sampled lists. Rotate the
// position across successive blocks; sequences persist across lists.
static bool m55_detail_select(uint64_t ordinal) {
    return (ordinal&15u)==(((ordinal>>4)*5u+3u)&15u);
}
enum { DI_INITIAL,DI_TARGET,DI_PROGRAM,DI_FSHASH,DI_DEBUG,DI_FEEDBACK,DI_PASS,DI_TOPO,
       DI_REGULAR,DI_CBUF,DI_IMAGE,DI_STORAGE,DI_DEFERRED,DI_HASH,DI_COUNT };
_Static_assert(DI_COUNT==14,"detail array size");
static _Thread_local bool m55_detail_draw,m55_detail_set;
static _Thread_local uint64_t m55_detail_draw_ord,m55_detail_set_ord,m55_detail_draw_t;
static _Thread_local unsigned m55_detail_phase;
static bool m55_detail_on(void) {
    if(!m55_hot_active) return false;
    static _Thread_local int enabled=-1;
    if(enabled<0) {
        const char *e=getenv("LARECOMP_M55_DIAG");
        enabled=e && !strcmp(e,"20");
    }
    return enabled;
}
static inline uint64_t m55_detail_set_begin(void) {
    return m55_detail_set ? SDL_GetTicksNS() : 0;
}
static inline void m55_detail_set_end(unsigned phase,uint64_t t) {
    if(m55_detail_set) {
        m55_hot.detail_ns[phase]+=SDL_GetTicksNS()-t;
        ++m55_hot.detail_calls[phase];
    }
}
static inline void m55_detail_draw_next(unsigned next) {
    if(m55_detail_draw) {
        uint64_t now=SDL_GetTicksNS();
        m55_hot.detail_ns[m55_detail_phase]+=now-m55_detail_draw_t;
        ++m55_hot.detail_calls[m55_detail_phase];
        m55_detail_draw_t=now;
        m55_detail_phase=next;
        if(next==DI_COUNT) {
            ++m55_hot.detail_pre_complete;
            m55_detail_draw=false;
        }
    }
}
"""
replace("static uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;",
        helper+"static uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;")
replace("       H_OI_ATTEMPT,H_OI_SINGLE,H_OI_AUDITS,H_OI_AUDIT_BAD,H_OI_AUDIT_NS,H_COUNT };",
        """       H_OI_ATTEMPT,H_OI_SINGLE,H_OI_AUDITS,H_OI_AUDIT_BAD,H_OI_AUDIT_NS,
       H_DI_DRAW,H_DI_SET,H_DI_COMPLETE,H_DI_EARLY,
       H_DI_NS0,H_DI_NS1,H_DI_NS2,H_DI_NS3,H_DI_NS4,H_DI_NS5,H_DI_NS6,H_DI_NS7,
       H_DI_NS8,H_DI_NS9,H_DI_NS10,H_DI_NS11,H_DI_NS12,H_DI_NS13,
       H_DI_CALL0,H_DI_CALL1,H_DI_CALL2,H_DI_CALL3,H_DI_CALL4,H_DI_CALL5,H_DI_CALL6,H_DI_CALL7,
       H_DI_CALL8,H_DI_CALL9,H_DI_CALL10,H_DI_CALL11,H_DI_CALL12,H_DI_CALL13,H_COUNT };""")
replace("#undef H\n}",
r"""    if(H(H_DI_DRAW) || H(H_DI_SET)) {
        LOG("[M55 HORIZON DRAW DETAIL] draws %llu sets %llu pre_complete %llu pre_early %llu\n",
            H(H_DI_DRAW),H(H_DI_SET),H(H_DI_COMPLETE),H(H_DI_EARLY));
        LOG("[M55 HORIZON DRAW DETAIL NS] initial %llu target %llu program %llu fshash %llu debug %llu feedback %llu pass %llu topology %llu\n",
            H(H_DI_NS0),H(H_DI_NS1),H(H_DI_NS2),H(H_DI_NS3),H(H_DI_NS4),H(H_DI_NS5),H(H_DI_NS6),H(H_DI_NS7));
        LOG("[M55 HORIZON DRAW DETAIL CALLS] initial %llu target %llu program %llu fshash %llu debug %llu feedback %llu pass %llu topology %llu\n",
            H(H_DI_CALL0),H(H_DI_CALL1),H(H_DI_CALL2),H(H_DI_CALL3),H(H_DI_CALL4),H(H_DI_CALL5),H(H_DI_CALL6),H(H_DI_CALL7));
        LOG("[M55 HORIZON SET DETAIL NS] regular %llu cbuf %llu image %llu storage %llu deferred %llu hash %llu\n",
            H(H_DI_NS8),H(H_DI_NS9),H(H_DI_NS10),H(H_DI_NS11),H(H_DI_NS12),H(H_DI_NS13));
        LOG("[M55 HORIZON SET DETAIL CALLS] regular %llu cbuf %llu image %llu storage %llu deferred %llu hash %llu\n",
            H(H_DI_CALL8),H(H_DI_CALL9),H(H_DI_CALL10),H(H_DI_CALL11),H(H_DI_CALL12),H(H_DI_CALL13));
    }
#undef H
}""")
# Preserve existing wrappers and their inclusive measurements. Close the
# active draw-preparation phase even when draw_ returns early.
replace("    uint64_t m55_draw_t=m55_hot_begin();\n    draw_(r, indexed);\n    m55_hot_end(CH_DRAW,m55_draw_t);",
        """    uint64_t m55_draw_t=m55_hot_begin();
    m55_detail_draw=m55_detail_on() && m55_detail_select(m55_detail_draw_ord++);
    if(m55_detail_draw) {
        ++m55_hot.detail_draws;
        m55_detail_phase=DI_INITIAL;
        m55_detail_draw_t=SDL_GetTicksNS();
    }
    draw_(r, indexed);
    if(m55_detail_draw) {
        m55_detail_draw_next(DI_COUNT);
        --m55_hot.detail_pre_complete;
        ++m55_hot.detail_pre_early;
    }
    m55_hot_end(CH_DRAW,m55_draw_t);""")
replace("    uint64_t t=m55_hot_begin();\n    VkDescriptorSet ds=m55_stage_set_impl(p,layout,set,stage,si,rscale_row0,tint,gx,gy,gz,pre_ii,dyn,ndyn);\n    m55_hot_end(CH_SET,t);",
        """    uint64_t t=m55_hot_begin();
    m55_detail_set=m55_detail_on() && m55_detail_select(m55_detail_set_ord++);
    if(m55_detail_set) ++m55_hot.detail_sets;
    VkDescriptorSet ds=m55_stage_set_impl(p,layout,set,stage,si,rscale_row0,tint,gx,gy,gz,pre_ii,dyn,ndyn);
    m55_detail_set=false;
    m55_hot_end(CH_SET,t);""")
# Scope anchors to the two actual functions so similar code elsewhere
# cannot accidentally receive a probe.
def region_edit(start,end,edits):
    global s
    a=s.index(start);b=s.index(end,a)
    part=s[a:b]
    for old,new in edits:
        if part.count(old)!=1: raise RuntimeError("Unexpected V11.0 regional anchor: "+old)
        part=part.replace(old,new,1)
    s=s[:a]+part+s[b:]
region_edit("static void draw_(CmdRec *r, bool indexed) {","m55_hot_end(CH_PRE,prof_tp_);",[
    ("    bool keep = false;","    m55_detail_draw_next(DI_TARGET);\n    bool keep = false;"),
    ("    ShaderKey vbase = vkey, fbase = fkey;","    m55_detail_draw_next(DI_PROGRAM);\n    ShaderKey vbase = vkey, fbase = fkey;"),
    ("    {   // fragment-shader hash:","    m55_detail_draw_next(DI_FSHASH);\n    {   // fragment-shader hash:"),
    ("        static uint64_t skip[128];","        m55_detail_draw_next(DI_DEBUG);\n        static uint64_t skip[128];"),
    ('    if (ct_on()) ct_draw(pr, "draw");','    m55_detail_draw_next(DI_FEEDBACK);\n    if (ct_on()) ct_draw(pr, "draw");'),
    ("    begin_pass();","    m55_detail_draw_next(DI_PASS);\n    begin_pass();\n    m55_detail_draw_next(DI_TOPO);"),
])
replace("    m55_hot_end(CH_PRE,prof_tp_);","    m55_detail_draw_next(DI_COUNT);\n    m55_hot_end(CH_PRE,prof_tp_);")
region_edit("static VkDescriptorSet m55_stage_set_impl(","static VkDescriptorSet stage_set(",[
    ("#ifdef __ANDROID__\n    int regular_count = planned ? plan->nregular : p->nbinds;",
     "    uint64_t m55_reg_t=m55_detail_set_begin();\n#ifdef __ANDROID__\n    int regular_count = planned ? plan->nregular : p->nbinds;"),
    ("            int ti = (int)b->binding - 32;","            uint64_t m55_img_t=m55_detail_set_begin();\n            int ti = (int)b->binding - 32;"),
    ("            w[n].pImageInfo = &ii[n];","            w[n].pImageInfo = &ii[n];\n            m55_detail_set_end(DI_IMAGE,m55_img_t);"),
    ("            bi[n] = cbuf_info(stage, si, (int)b->binding, gx, gy, gz);",
     "            uint64_t m55_cb_t=m55_detail_set_begin();\n            bi[n] = cbuf_info(stage, si, (int)b->binding, gx, gy, gz);\n            m55_detail_set_end(DI_CBUF,m55_cb_t);"),
    ("        } else if (b->type == VK_DESCRIPTOR_TYPE_STORAGE_BUFFER) {",
     "        } else if (b->type == VK_DESCRIPTOR_TYPE_STORAGE_BUFFER) {\n            uint64_t m55_st_t=m55_detail_set_begin();"),
    ("        } else {\n            continue;  // rscale / tint:",
     "            m55_detail_set_end(DI_STORAGE,m55_st_t);\n        } else {\n            continue;  // rscale / tint:"),
    ("#ifdef __ANDROID__\n    int deferred_count = planned ? plan->ndeferred : p->nbinds;",
     "    m55_detail_set_end(DI_REGULAR,m55_reg_t);\n    uint64_t m55_def_t=m55_detail_set_begin();\n#ifdef __ANDROID__\n    int deferred_count = planned ? plan->ndeferred : p->nbinds;"),
    ("    uint64_t m55_offset_t=m55_hot_begin(),m55_offset_audit_ns=0;",
     "    m55_detail_set_end(DI_DEFERRED,m55_def_t);\n    uint64_t m55_offset_t=m55_hot_begin(),m55_offset_audit_ns=0;"),
    (hash_start,"        uint64_t m55_hash_t=m55_detail_set_begin();\n"+hash_start),
    (hash_end,hash_end+"\n        m55_detail_set_end(DI_HASH,m55_hash_t);"),
])
replace("        m55_render_add(H_OI_AUDIT_NS,m55_hot.offset_audit_ns);",
        """        m55_render_add(H_OI_AUDIT_NS,m55_hot.offset_audit_ns);
        if(m55_hot.detail_draws || m55_hot.detail_sets) {
            m55_render_add(H_DI_DRAW,m55_hot.detail_draws);
            m55_render_add(H_DI_SET,m55_hot.detail_sets);
            m55_render_add(H_DI_COMPLETE,m55_hot.detail_pre_complete);
            m55_render_add(H_DI_EARLY,m55_hot.detail_pre_early);
            for(unsigned i=0;i<DI_COUNT;i++) {
                m55_render_add(H_DI_NS0+i,m55_hot.detail_ns[i]);
                m55_render_add(H_DI_CALL0+i,m55_hot.detail_calls[i]);
            }
        }""")
replace("[M55 V10.9] session diag","[M55 V11.0] session diag")
if block(s,hash_start,hash_end)!=original_hash: raise RuntimeError("V11.0 modified descriptor hashing")
if block(s,cache_start,cache_end)!=original_cache: raise RuntimeError("V11.0 modified descriptor cache")
for a in ("gpu_busy_total += ns;","q->out[k][1] = delivered;",
          "if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);",
          "if (ndyn) *ndyn = nd;","bi[i].offset = 0;",
          'offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;',
          "vkCmdDrawIndexed(cb, icount, inst, 0, base_vertex, base_inst);",
          "plat_frame_work_gpu((uint64_t)(hint_busy * 1e6), no_gpu ? 0 : gpu, budget, (uint64_t)(game_busy * 1e6));"):
    if a not in s: raise RuntimeError("V11.0 invariant missing: "+a)
test="#include <stdint.h>\n#include <stdbool.h>\n#include <assert.h>\n"+helper.split("enum { DI_INITIAL")[0]+r"""
int main(void) {
    unsigned seen[16]={0};
    for(uint64_t block=0;block<16;block++) {
        unsigned count=0;
        for(unsigned j=0;j<16;j++) if(m55_detail_select(block*16+j)) { ++seen[j];++count; }
        assert(count==1);
    }
    for(unsigned j=0;j<16;j++) assert(seen[j]==1);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"detail.c";exe=Path(td)/"detail"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-9])")','mode.matches("([1-9]|1[0-9]|20)")')
replace('botwrecomp-V10.9-diag','botwrecomp-V11.0-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.9"','versionName = "0.6.4-beta-m55-v11.0"')
replace("versionCode = 114","versionCode = 115")
p.write_text(s)
print("PASS: V11.0 rotating detail sampling and unchanged hash/cache/offset policy")
