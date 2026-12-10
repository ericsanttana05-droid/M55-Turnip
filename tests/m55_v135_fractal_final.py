#!/usr/bin/env python3
"""V13.5: hardware CRC memo indexing, narrow post barriers, opt-in depth stores, PGO hooks."""
from pathlib import Path
import sys, subprocess, tempfile
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def once(old,new):
    global s
    if s.count(old)!=1: raise RuntimeError("V13.5 anchor mismatch: "+old)
    s=s.replace(old,new,1)

# CRC is ONLY a cache-slot hint. Canonical key hashing and exact full
# memcmp remain unchanged, including persistent pipeline identities.
crc=r"""
static inline unsigned m55_crc_slot_soft(uint64_t a,uint64_t b,uint64_t c) {
    return (unsigned)((a>>4)^(a>>11)^b^c)&15u;
}
#if defined(__ANDROID__) && defined(__aarch64__)
#include <sys/auxv.h>
#include <asm/hwcap.h>
#include <arm_acle.h>
__attribute__((target("crc")))
static unsigned m55_crc_slot_hw(uint64_t a,uint64_t b,uint64_t c) {
    uint32_t h=__crc32cd(0,a);
    h=__crc32cd(h,b);
    h=__crc32cd(h,c);
    return h&15u;
}
#endif
static unsigned m55_crc_slot(uint64_t a,uint64_t b,uint64_t c) {
#if defined(__ANDROID__) && defined(__aarch64__) && defined(HWCAP_CRC32)
    static int enabled=-1;
    if(enabled<0) {
        const char *e=getenv("LARECOMP_M55_CRC");
        enabled=m55_deep_on() && (!e || !strcmp(e,"1")) && (getauxval(AT_HWCAP)&HWCAP_CRC32)!=0;
        LOG("[M55 V13.5 FINAL] hardware CRC32C slot index %d\n",enabled);
    }
    if(enabled) return m55_crc_slot_hw(a,b,c);
#endif
    return m55_crc_slot_soft(a,b,c);
}
"""
a=s.index("static uint64_t m55_v133_pipe_hash(")
z=s.index("\n}",a)+2
old=s[a:z]
oldslot="""    unsigned slot=(unsigned)((p>>4)^(p>>11)^k->topo_class^
                      ((unsigned)k->blend_on<<1)^k->write_mask[0]^
                      (unsigned)k->color[0]^k->prim_restart)&15u;"""
assert old.count(oldslot)==1,old
new=old.replace(oldslot,r"""    unsigned slot=m55_crc_slot((uint64_t)p,
        (uint64_t)k->topo_class^((uint64_t)k->blend_on<<1)^k->write_mask[0],
        (uint64_t)k->color[0]^k->prim_restart);""")
once(old,crc+"\n"+new)
# Keep CRC capability checks local to the optional ARM64 helper.
# Test exact fallback index and canonical hash equality independently.
# Experimental depth-store optimization: start only on a draw known
# not to write D/S, LOAD only, depth-only aspect (no stencil), dynamic
# rendering, Vulkan 1.3. Close before a write or ANY clear. No alias/
# feedback passes eligible. Explicit opt-in, never default.
once("static uint32_t pass_written;  // Attachments written by clears or draws in this pass (depth and stencil share bit 8).",
r"""static uint32_t pass_written;  // Attachments written by clears or draws in this pass (depth and stencil share bit 8).
#ifdef __ANDROID__
static bool m55_depth_request,m55_depth_active;
static uint64_t m55_depth_candidates,m55_depth_stores_none,m55_depth_restarts,m55_depth_audit_writes,m55_post_barriers;
#endif""")
once("    if (prof && line < 4096) prof_end_line[line]++;",
r"""#ifdef __ANDROID__
    if(m55_deep_on() && pass_depth!=VK_FORMAT_UNDEFINED && !(pass_written&(1u<<8)))
        m55_depth_candidates++;
    if(m55_depth_active) {
        if(pass_written&(1u<<8)) {
            m55_depth_audit_writes++;
            FATAL("M55 depth STORE_NONE invariant violated\n");
        }
        m55_depth_active=false;
    }
#endif
    if (prof && line < 4096) prof_end_line[line]++;""")
# Restrict modification to the main begin_pass region, not post/readback.
a=s.index("static void begin_pass(void) {")
z=s.index("\nstatic void pass_size(",a)
part=s[a:z]
mark="    VkRenderingInfo ri ="
assert part.count(mark)==1
part=part.replace(mark,r"""#ifdef __ANDROID__
    static int depth_mode=-1;
    if(depth_mode<0) {
        const char *e=getenv("LARECOMP_M55_DEPTH_NONE");
        depth_mode=m55_deep_on() && e && !strcmp(e,"1") && g_vk.dyn_render &&
                   g_vk.props.apiVersion>=VK_API_VERSION_1_3;
        LOG("[M55 V13.5 FINAL] experimental depth store none %d\n",depth_mode);
    }
    bool m55_no_depth_store=depth_mode && m55_depth_request && has_d && !has_s &&
        !naliases && !ninplace && !nfeedback && da.loadOp==VK_ATTACHMENT_LOAD_OP_LOAD;
    if(m55_no_depth_store) da.storeOp=VK_ATTACHMENT_STORE_OP_NONE;
#endif
    VkRenderingInfo ri =""")
mark="    in_pass = true;\n    pass_written = cleared_at_load;"
assert part.count(mark)==1
part=part.replace(mark,r"""    in_pass = true;
    pass_written = cleared_at_load;
#ifdef __ANDROID__
    m55_depth_active=m55_no_depth_store;
    if(m55_depth_active) m55_depth_stores_none++;
#endif""")
s=s[:a]+part+s[z:]
# Every explicit clear first leaves a NONE-store pass, even color clears,
# to keep pre-scanned load operations out of this experimental path.
a=s.index("static void clear(int index, int kind,")
z=s.index("\n}",a)+2
part=s[a:z]
mark="    begin_pass();"
assert part.count(mark)==1
part=part.replace(mark,r"""#ifdef __ANDROID__
    if(m55_depth_active) {
        m55_depth_restarts++;
        vk_end_pass();
    }
    m55_depth_request=false;
#endif
    begin_pass();""")
s=s[:a]+part+s[z:]
once("    const uint32_t draw_w = draw_writes(pr);\n    resolve_feedback(pr, draw_w);",
r"""    const uint32_t draw_w = draw_writes(pr);
#ifdef __ANDROID__
    if(m55_depth_active && ((draw_w&(1u<<8)) || naliases)) {
        m55_depth_restarts++;
        vk_end_pass();
    }
#endif
    resolve_feedback(pr, draw_w);""")
# Request scope around the sole normal draw begin_pass call. The
# clear helper is the other caller; assert the call sites.
a=s.index("static void draw_(CmdRec *r, bool indexed) {")
z=s.index("\n}",a)+2
part=s[a:z]
assert part.count("    begin_pass();")==1
part=part.replace("    begin_pass();",r"""#ifdef __ANDROID__
    if(m55_depth_active && (nfeedback || ninplace || naliases)) {
        m55_depth_restarts++;
        vk_end_pass();
    }
    m55_depth_request=!(draw_w&(1u<<8));
#endif
    begin_pass();
#ifdef __ANDROID__
    m55_depth_request=false;
#endif""")
s=s[:a]+part+s[z:]
assert s.count("    begin_pass();")==2

# Specialize ONLY built-in fullscreen post passes: no vertex buffers,
# no vertex descriptors, no depth/stencil, all sampled inputs fragment.
# Retain ALL_COMMANDS source and all memory writes, color attachment
# read/write destination (including load/clear). Normal game barriers unchanged.
a=s.index("static void post_pass(VkCommandBuffer cb,")
z=s.index("\n}",a)+2
part=s[a:z]
assert part.count("    vk_full_barrier(cb);")==1
part=part.replace("    vk_full_barrier(cb);",r"""#ifdef __ANDROID__
    static int narrow=-1;
    if(narrow<0) {
        const char *e=getenv("LARECOMP_M55_POST_BARRIER");
        narrow=m55_deep_on() && (!e || !strcmp(e,"1"));
        LOG("[M55 V13.5 FINAL] specialized post barrier %d\n",narrow);
    }
    if(narrow) {
        VkMemoryBarrier2 mb={.sType=VK_STRUCTURE_TYPE_MEMORY_BARRIER_2,
            .srcStageMask=VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT,
            .srcAccessMask=VK_ACCESS_2_MEMORY_WRITE_BIT,
            .dstStageMask=VK_PIPELINE_STAGE_2_FRAGMENT_SHADER_BIT|VK_PIPELINE_STAGE_2_COLOR_ATTACHMENT_OUTPUT_BIT,
            .dstAccessMask=VK_ACCESS_2_SHADER_SAMPLED_READ_BIT|VK_ACCESS_2_COLOR_ATTACHMENT_READ_BIT|VK_ACCESS_2_COLOR_ATTACHMENT_WRITE_BIT};
        VkDependencyInfo di={.sType=VK_STRUCTURE_TYPE_DEPENDENCY_INFO,.memoryBarrierCount=1,.pMemoryBarriers=&mb};
        vkCmdPipelineBarrier2(cb,&di);
        m55_post_barriers++;
    } else
#endif
    vk_full_barrier(cb);""")
s=s[:a]+part+s[z:]
once("    m55_deep_report();",
r"""    m55_deep_report();
    if(m55_deep_on()) LOG("[M55 V13.5 FINAL] cumulative depth_readonly %llu depth_none %llu restarts %llu invariant_writes %llu post_barriers %llu\n",
        (unsigned long long)m55_depth_candidates,(unsigned long long)m55_depth_stores_none,
        (unsigned long long)m55_depth_restarts,(unsigned long long)m55_depth_audit_writes,
        (unsigned long long)m55_post_barriers);
#ifdef M55_PGO_GENERATE
    extern int __llvm_profile_write_file(void);
    static uint64_t pgo_start;
    static bool pgo_written;
    uint64_t pgo_now=SDL_GetTicksNS();
    if(!pgo_start) pgo_start=pgo_now;
    if(!pgo_written && pgo_now-pgo_start>=60000000000ull) {
        pgo_written=true;
        LOG("[M55 PGO] checkpoint result %d\n",__llvm_profile_write_file());
    }
#endif""")
for x in ("ca[i].storeOp = VK_ATTACHMENT_STORE_OP_STORE;",
          "if (!no_barrier && AB(\"nobarrier\") != 1) vk_full_barrier(cb);",
          "vkWaitForFences(g_vk.dev, 1, &seq_fence[want % SEQ_FENCES]",
          "vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence)",
          "if(e->hash && !memcmp(&e->key,k,sizeof *k)) return e->hash;",
          "uint64_t h=hash_words(0xcbf29ce484222325ull,k,sizeof *k);",
          ".stage = VK_SHADER_STAGE_VERTEX_BIT,\n         .module = vk_builtin_shader(\"post.vert\")",
          "VkPipelineVertexInputStateCreateInfo vi = {.sType = VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};",
          "vkCmdPushConstants(cb, post_layout, VK_SHADER_STAGE_FRAGMENT_BIT"):
    assert x in s,x
# Test the production fallback and slot collision invariance using
# exact helper with a mocked selector; hardware instruction requires
# device execution, not claimed by the host test.
a=s.index("static uint64_t hash_words(uint64_t h, const void *p, size_t n) {")
hashfn=s[a:s.index("\n}",a)+2]
test=r"""
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <assert.h>
typedef struct {void *prog;uint32_t color[8],write_mask[8];uint8_t topo_class,blend_on,prim_restart;uint8_t other[648];} PipeKey;
typedef struct {PipeKey key;uint64_t hash;} M55PipeHashMemo;
"""+crc+"\n"+hashfn+"\n"+new+r"""
static uint32_t rng=0x135cafeu;
static uint32_t rnd(void){rng=rng*1664525u+1013904223u;return rng>>8;}
int main(void) {
    M55PipeHashMemo memo[16]={0};
    PipeKey keys[64]={0};
    for(unsigned i=0;i<64;i++) keys[i].color[0]=i;
    for(unsigned i=0;i<65536;i++) {
        PipeKey *k=&keys[rnd()%64];
        if(i%3==0) k->other[rnd()%sizeof k->other]^=(uint8_t)(rnd()|1);
        uint64_t h=hash_words(0xcbf29ce484222325ull,k,sizeof *k);
        assert(m55_v133_pipe_hash(memo,k)==(h?h:1));
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"final.c";exe=Path(td)/"final"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
# CMake optional Clang instrumented and profile-use builds; ordinary
# release has neither instrumentation nor a synthetic profile.
p=root/"android/botwrecompandroid/app/src/main/cpp/CMakeLists.txt"
s=p.read_text()
s+=r"""
# M55 V13.5: same-source PGO workflow, opt-in only.
set(M55_PGO_MODE "$ENV{M55_PGO_MODE}")
if(M55_PGO_MODE STREQUAL "generate")
    target_compile_options(main PRIVATE
        "$<$<COMPILE_LANGUAGE:C,CXX>:-fprofile-instr-generate>"
        "$<$<COMPILE_LANGUAGE:C,CXX>:-fprofile-update=atomic>")
    target_compile_definitions(main PRIVATE M55_PGO_GENERATE=1)
    target_link_options(main PRIVATE -fprofile-instr-generate)
elseif(M55_PGO_MODE STREQUAL "use")
    set(M55_PGO_DATA "$ENV{M55_PGO_DATA}")
    if(NOT IS_ABSOLUTE "\${M55_PGO_DATA}" OR NOT EXISTS "\${M55_PGO_DATA}")
        message(FATAL_ERROR "PGO requires an absolute existing matching .profdata")
    endif()
    target_compile_options(main PRIVATE
        "$<$<COMPILE_LANGUAGE:C,CXX>:-fprofile-instr-use=\${M55_PGO_DATA}>"
        "$<$<COMPILE_LANGUAGE:C,CXX>:-Werror=profile-instr-out-of-date>")
elseif(NOT M55_PGO_MODE STREQUAL "" AND NOT M55_PGO_MODE STREQUAL "off")
    message(FATAL_ERROR "Unknown M55_PGO_MODE")
endif()
""".replace(r"\$","$")
p.write_text(s)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
once("    settings_load();\n#ifdef __ANDROID__",
r"""    settings_load();
#ifdef M55_PGO_GENERATE
    extern void __llvm_profile_set_filename(const char *);
    const char *m55_profpath=getenv("LLVM_PROFILE_FILE");
    if(m55_profpath && *m55_profpath) __llvm_profile_set_filename(m55_profpath);
    LOG("[M55 PGO] instrumented build; profile output %s\n",m55_profpath ? m55_profpath : "default");
#endif
#ifdef __ANDROID__""")
# One variable for experimental depth mode (native settings).
once('            const char *d=getenv("LARECOMP_M55_DEEP");',
r"""            const char *d=getenv("LARECOMP_M55_DEEP");
            const char *ds=getenv("LARECOMP_M55_DEPTH_NONE");
            if(ds && !strcmp(ds,"1") && !getenv("LARECOMP_M55_DIAG"))
                setenv("LARECOMP_M55_DIAG","39",0);""")
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v13.4"','versionName = "0.6.4-beta-m55-v13.5"')
once("versionCode = 136","versionCode = 137")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once("botwrecomp-V13.4-diag","botwrecomp-V13.5-diag")
once('            File games = new File(getExternalFilesDir(null), "extracted");',
r"""            File games = new File(getExternalFilesDir(null), "extracted");
            File profdir = getExternalFilesDir(null);
            if (profdir != null)
                setenv("LLVM_PROFILE_FILE", new File(profdir, "m55-v13.5-%p.profraw").getAbsolutePath());""")
p.write_text(s)
print("PASS: V13.5 65536 exact hash cases; guarded depth, post barriers, PGO hooks")
