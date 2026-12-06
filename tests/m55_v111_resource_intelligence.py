#!/usr/bin/env python3
"""V11.1: sampled resource paths, pass reuse/open, feedback subphases."""
from pathlib import Path
import re
import sys
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def replace(old,new):
    global s
    if s.count(old)!=1: raise RuntimeError("Unexpected V11.1 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"20"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"21"))',text)
    if not n: raise RuntimeError("V11.1 missing mode 20 checks")
    return text
s=extend_mode(s)
replace('        enabled=e && !strcmp(e,"20");','        enabled=e && (!strcmp(e,"20") || !strcmp(e,"21"));')
replace("    uint64_t detail_ns[14],detail_calls[14],detail_draws,detail_sets,detail_pre_complete,detail_pre_early;",
        """    uint64_t detail_ns[14],detail_calls[14],detail_draws,detail_sets,detail_pre_complete,detail_pre_early;
    uint64_t resource_ns[19],resource_calls[19],resource_bytes[19],resource_fb_tex,resource_fb_copy,resource_fb_inplace;""")
helper=r"""
enum { RI_DRIVER,RI_CONST,RI_ZERO,RI_PATCH,RI_DIRECT,RI_UI,RI_WINDOW,RI_GUEST,
       RI_HIT,RI_MISS,RI_POOL_COMPARE,RI_POOL_COPY,
       RI_ALIAS,RI_FEEDBACK,RI_SNAPSHOT,RI_REUSE,RI_OPEN,RI_REOPEN,RI_FAILED,RI_COUNT };
_Static_assert(RI_COUNT==19,"resource array size");
static _Thread_local bool m55_resource_cbuf;
static bool m55_resource_enabled(void) {
    static _Thread_local int enabled=-1;
    if(enabled<0) {
        const char *e=getenv("LARECOMP_M55_DIAG");
        enabled=e && !strcmp(e,"21");
    }
    return enabled;
}
static inline void m55_resource_note(unsigned phase,uint64_t start,uint64_t bytes) {
    m55_hot.resource_ns[phase]+=SDL_GetTicksNS()-start;
    ++m55_hot.resource_calls[phase];
    m55_hot.resource_bytes[phase]+=bytes;
}
// Return the original result unchanged; range is the actual descriptor range.
static inline VkDescriptorBufferInfo m55_resource_cbuf_result(unsigned phase,uint64_t start,VkDescriptorBufferInfo d) {
    if(m55_resource_cbuf) m55_resource_note(phase,start,d.range);
    return d;
}
"""
replace("static uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;",helper+"static uint64_t prof_dsw, prof_cbuf, prof_set_hits, prof_set_miss;")
replace("       H_DI_CALL8,H_DI_CALL9,H_DI_CALL10,H_DI_CALL11,H_DI_CALL12,H_DI_CALL13,H_COUNT };",
        """       H_DI_CALL8,H_DI_CALL9,H_DI_CALL10,H_DI_CALL11,H_DI_CALL12,H_DI_CALL13,
       H_RI_NS0,H_RI_NS_END=H_RI_NS0+18,H_RI_CALL0,H_RI_CALL_END=H_RI_CALL0+18,
       H_RI_BYTE0,H_RI_BYTE_END=H_RI_BYTE0+18,H_RI_FB_TEX,H_RI_FB_COPY,H_RI_FB_INPLACE,H_COUNT };""")
replace("#undef H\n}",
r"""    if(H(H_RI_CALL0) || H(H_RI_CALL0+1) || H(H_RI_CALL0+2) || H(H_RI_CALL0+3) || H(H_RI_CALL0+4) || H(H_RI_CALL0+5) || H(H_RI_CALL0+6) || H(H_RI_CALL0+7) || H(H_RI_CALL0+12)) {
        static const char *const names[19]={"driver","shader_const","zero","upsample_patch","direct","ui_patch","window","guest",
            "guest_hit","guest_miss","pool_compare","pool_copy","alias","feedback","snapshot","pass_reuse","pass_open","pass_reopen","pass_failed"};
        for(unsigned i=0;i<19;i++) {
            if(H(H_RI_CALL0+i))
                LOG("[M55 HORIZON RESOURCE] phase %s calls %llu ns %llu bytes %llu\n",
                    names[i],H(H_RI_CALL0+i),H(H_RI_NS0+i),H(H_RI_BYTE0+i));
        }
        LOG("[M55 HORIZON FEEDBACK DETAIL] texture_candidates %llu snapshot_entries %llu inplace_entries %llu\n",
            H(H_RI_FB_TEX),H(H_RI_FB_COPY),H(H_RI_FB_INPLACE));
    }
#undef H
}""")
# Classify each return in cbuf_info without changing its actual result.
a=s.index("static VkDescriptorBufferInfo cbuf_info(")
b=s.index("\n}\n",a)+3
part=s[a:b]
part=part.replace("    static const uint8_t zeros[0x10000];",
                  "    uint64_t m55_ri_start=m55_resource_cbuf ? SDL_GetTicksNS() : 0;\n    static const uint8_t zeros[0x10000];",1)
def classify(m):
    expr=m.group(1)
    if "copy_dedupe(" in expr: phase="RI_DRIVER"
    elif "guest_copy(ss->" in expr: phase="RI_CONST"
    elif "guest_copy(r.addr" in expr: phase="RI_GUEST"
    elif "ubo_span(c, size)" in expr: phase="RI_UI"
    elif "zero_span" in expr or "zeros" in expr or "ubo_span(sp, size)" in expr: phase="RI_ZERO"
    elif expr=="d":
        prefix=part[max(0,m.start()-180):m.start()]
        if "cbwin_bind(" in prefix: phase="RI_WINDOW"
        elif "ubo_direct(" in prefix: phase="RI_DIRECT"
        elif "up_patch(" in prefix: phase="RI_PATCH"
        else: raise RuntimeError("Unknown cbuf d return: "+prefix)
    else: raise RuntimeError("Unknown cbuf return: "+expr)
    return "return m55_resource_cbuf_result("+phase+",m55_ri_start,"+expr+");"
part,n=re.subn(r'\breturn ([^;\n]+);',classify,part)
if n<10 or "RI_GUEST" not in part or "RI_ZERO" not in part: raise RuntimeError("Incomplete cbuf classification")
s=s[:a]+part+s[b:]
replace("            bi[n] = cbuf_info(stage, si, (int)b->binding, gx, gy, gz);",
        """            m55_resource_cbuf=m55_detail_set && m55_resource_enabled();
            bi[n] = cbuf_info(stage, si, (int)b->binding, gx, gy, gz);
            m55_resource_cbuf=false;""")
# Guest copy timing includes lookup and on misses the existing copy path.
a=s.index("static VkSpan guest_copy(uint64_t addr, uint64_t size, M55CopyKind kind) {")
b=s.index("\n}\n",a)+3
part=s[a:b]
def local(old,new):
    global part
    if part.count(old)!=1: raise RuntimeError("Unexpected V11.1 guest anchor "+old)
    part=part.replace(old,new,1)
local("M55CopyKind kind) {","M55CopyKind kind) {\n    uint64_t m55_guest_t=m55_resource_cbuf ? SDL_GetTicksNS() : 0;")
local("    if (hit) return gcopy[slot].span;",
      "    if (hit) { if(m55_resource_cbuf) m55_resource_note(RI_HIT,m55_guest_t,size); return gcopy[slot].span; }")
local("    return s;\n}","    if(m55_resource_cbuf) m55_resource_note(RI_MISS,m55_guest_t,size);\n    return s;\n}")
s=s[:a]+part+s[b:]
# Time the actual comparison plan and copy application, without changing
# the adaptive profiler's clock boundaries or selection.
replace("    M55FinePlan plan = m55_fine_plan(dst, src, initialized, mode);",
        """    bool m55_ri_pool=m55_resource_cbuf && !sample;
    uint64_t m55_cmp_t=m55_ri_pool ? SDL_GetTicksNS() : 0;
    M55FinePlan plan = m55_fine_plan(dst, src, initialized, mode);
    uint64_t m55_cmp_end=m55_ri_pool ? SDL_GetTicksNS() : 0;""")
# Fine apply is used by the runtime once; keep the original assignment.
pattern=r'    unsigned n = m55_fine_apply\(dst, src, plan\);'
m=list(re.finditer(pattern,s))
if len(m)!=1: raise RuntimeError("V11.1 fine apply anchor")
s=s[:m[0].start()]+"""    uint64_t m55_apply_t=m55_ri_pool ? SDL_GetTicksNS() : 0;
    unsigned n = m55_fine_apply(dst, src, plan);
    uint64_t m55_apply_end=m55_ri_pool ? SDL_GetTicksNS() : 0;"""+s[m[0].end():]
# Aggregate after the existing adaptive observation to minimize influence.
replace("    atomic_fetch_add_explicit(&m55_pool_compared, plan.budget, memory_order_relaxed);",
        """    if(m55_ri_pool) {
        m55_hot.resource_ns[RI_POOL_COMPARE]+=m55_cmp_end-m55_cmp_t;
        ++m55_hot.resource_calls[RI_POOL_COMPARE];
        m55_hot.resource_bytes[RI_POOL_COMPARE]+=plan.budget;
        m55_hot.resource_ns[RI_POOL_COPY]+=m55_apply_end-m55_apply_t;
        ++m55_hot.resource_calls[RI_POOL_COPY];
        m55_hot.resource_bytes[RI_POOL_COPY]+=n;
    }
    atomic_fetch_add_explicit(&m55_pool_compared, plan.budget, memory_order_relaxed);""")
# Draw-level subphases on the same selected draw as V11.0.
a=s.index("static void draw_(CmdRec *r, bool indexed) {")
b=s.index("    m55_hot_end(CH_PRE,prof_tp_);",a)
part=s[a:b]
local("    alias_draw_check();",
      """    bool m55_ri_draw=m55_detail_draw && m55_resource_enabled();
    uint64_t m55_ri_t=m55_ri_draw ? SDL_GetTicksNS() : 0;
    alias_draw_check();
    if(m55_ri_draw) { m55_resource_note(RI_ALIAS,m55_ri_t,0); m55_ri_t=SDL_GetTicksNS(); }""")
local("    resolve_feedback(pr, draw_w);",
      """    resolve_feedback(pr, draw_w);
    if(m55_ri_draw) {
        m55_resource_note(RI_FEEDBACK,m55_ri_t,0);
        m55_hot.resource_fb_tex+=(uint64_t)pr->vi->ntex+pr->fi->ntex;
        m55_hot.resource_fb_copy+=nfeedback;
        m55_hot.resource_fb_inplace+=ninplace;
        m55_ri_t=SDL_GetTicksNS();
    }""")
local("    m55_detail_draw_next(DI_PASS);\n    begin_pass();\n    m55_detail_draw_next(DI_TOPO);",
      """    if(m55_ri_draw) m55_resource_note(RI_SNAPSHOT,m55_ri_t,0);
    m55_detail_draw_next(DI_PASS);
    bool m55_had_pass=false,m55_reuse_pass=false;
    if(m55_ri_draw) {
        m55_had_pass=in_pass;
        m55_reuse_pass=in_pass && !st.rt_dirty;
        m55_ri_t=SDL_GetTicksNS();
    }
    begin_pass();
    if(m55_ri_draw)
        m55_resource_note(!in_pass ? RI_FAILED : m55_reuse_pass ? RI_REUSE : m55_had_pass ? RI_REOPEN : RI_OPEN,m55_ri_t,0);
    m55_detail_draw_next(DI_TOPO);""")
s=s[:a]+part+s[b:]
replace("            m55_render_add(H_DI_EARLY,m55_hot.detail_pre_early);",
        """            m55_render_add(H_DI_EARLY,m55_hot.detail_pre_early);
            for(unsigned i=0;i<RI_COUNT;i++) {
                m55_render_add(H_RI_NS0+i,m55_hot.resource_ns[i]);
                m55_render_add(H_RI_CALL0+i,m55_hot.resource_calls[i]);
                m55_render_add(H_RI_BYTE0+i,m55_hot.resource_bytes[i]);
            }
            m55_render_add(H_RI_FB_TEX,m55_hot.resource_fb_tex);
            m55_render_add(H_RI_FB_COPY,m55_hot.resource_fb_copy);
            m55_render_add(H_RI_FB_INPLACE,m55_hot.resource_fb_inplace);""")
replace("[M55 V11.0] session diag","[M55 V11.1] session diag")
for a in ("if (in_pass && !st.rt_dirty) return;",
          'if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);',
          "m55_pool_writable(slots[k].seq, done, pending)",
          "if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);",
          "if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2)",
          "if (ndyn) *ndyn = nd;","bi[i].offset = 0;",
          'offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;',
          "gpu_busy_total += ns;","q->out[k][1] = delivered;",
          "vkCmdDrawIndexed(cb, icount, inst, 0, base_vertex, base_inst);"):
    if a not in s: raise RuntimeError("V11.1 invariant missing: "+a)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-9]|20)")','mode.matches("([1-9]|1[0-9]|2[01])")')
replace('botwrecomp-V11.0-diag','botwrecomp-V11.1-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v11.0"','versionName = "0.6.4-beta-m55-v11.1"')
replace("versionCode = 115","versionCode = 116")
p.write_text(s)
print("PASS: V11.1 resource return classification, pass/feedback probes and original policy invariants")
