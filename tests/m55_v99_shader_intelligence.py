#!/usr/bin/env python3
"""V9.9: matched shader phase telemetry, no shader policy changes."""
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
        raise RuntimeError("Unexpected V9.9 anchor: "+old)
    s=s.replace(old,new,1)
helper=r"""
enum { HS_TRANS_VS,HS_TRANS_FS,HS_TRANS_CS,HS_SPV_VS,HS_SPV_FS,HS_SPV_CS,
       HS_PIPE_CACHE,HS_PIPE_FULL,HS_PIPE_CS,HS_WAIT,HS_SKIP_SHADER,
       HS_SKIP_PIPE,HS_SKIP_CS,HS_SKIP_COLLISION,HS_META_OK,HS_COUNT };
enum { HS_OK,HS_FAIL,HS_REQUIRED };
typedef struct { _Atomic uint64_t calls,ns,fail,required; } HShaderStat;
static _Atomic bool m55_shader_profile;
static HShaderStat m55_shader_stats[HS_COUNT];
static uint64_t m55_shader_begin(void) {
    return atomic_load_explicit(&m55_shader_profile,memory_order_relaxed) ? plat_now_ns() : 0;
}
static void m55_shader_record(unsigned phase,uint64_t ns,unsigned result) {
    if(!atomic_load_explicit(&m55_shader_profile,memory_order_relaxed)) return;
    HShaderStat *st=&m55_shader_stats[phase];
    atomic_fetch_add_explicit(&st->calls,1,memory_order_relaxed);
    atomic_fetch_add_explicit(&st->ns,ns,memory_order_relaxed);
    if(result==HS_FAIL) atomic_fetch_add_explicit(&st->fail,1,memory_order_relaxed);
    if(result==HS_REQUIRED) atomic_fetch_add_explicit(&st->required,1,memory_order_relaxed);
}
static void m55_shader_end(unsigned phase,uint64_t start,unsigned result) {
    if(start) m55_shader_record(phase,plat_now_ns()-start,result);
}
static unsigned m55_shader_vk_result(VkResult r) {
    return r==VK_SUCCESS ? HS_OK : r==VK_PIPELINE_COMPILE_REQUIRED ? HS_REQUIRED : HS_FAIL;
}
static void m55_shader_report(const char *where) {
    if(!atomic_load_explicit(&m55_shader_profile,memory_order_relaxed)) return;
    static const char *const names[HS_COUNT]={
        "translate_vs","translate_fs","translate_cs","spirv_vs","spirv_fs","spirv_cs",
        "graphics_cache_probe","graphics_full","compute_pipeline","build_wait",
        "skip_shader","skip_pipeline","skip_compute","skip_collision","meta_program_ok"};
    for(unsigned i=0;i<HS_COUNT;i++) {
        HShaderStat *st=&m55_shader_stats[i];
        uint64_t calls=atomic_exchange_explicit(&st->calls,0,memory_order_relaxed);
        uint64_t ns=atomic_exchange_explicit(&st->ns,0,memory_order_relaxed);
        uint64_t fail=atomic_exchange_explicit(&st->fail,0,memory_order_relaxed);
        uint64_t required=atomic_exchange_explicit(&st->required,0,memory_order_relaxed);
        if(calls || ns || fail || required)
            LOG("[M55 HORIZON SHADER] where %s phase %s calls %llu ns %llu fail %llu required %llu\n",
                where,names[i],(unsigned long long)calls,(unsigned long long)ns,
                (unsigned long long)fail,(unsigned long long)required);
    }
}
"""
replace("static _Atomic uint64_t stat_meta_hits, stat_meta_misses;",
        "static _Atomic uint64_t stat_meta_hits, stat_meta_misses;\n"+helper)
replace("    stat_build_wait_ns += dt;","    stat_build_wait_ns += dt;\n    m55_shader_record(HS_WAIT,dt,HS_OK);")
replace("void vk_shader_build_report(const char *where) {",
        'void vk_shader_build_report(const char *where) {\n    m55_shader_report(where ? where : "?");')
replace("    m55_pool_report();","    m55_pool_report();\n    m55_shader_report(\"interval\");")
replace("    if (from_meta && ok) atomic_fetch_add_explicit(&stat_meta_hits, 1, memory_order_relaxed);",
        """    if (from_meta && ok) {
        atomic_fetch_add_explicit(&stat_meta_hits, 1, memory_order_relaxed);
        m55_shader_record(HS_META_OK,0,HS_OK);
    }""")
replace("""    uint32_t *sv = vk_glsl_to_spirv_ex(p->vi->msl, STAGE_VERTEX, "vs", &nv, &vs_spv_h);
    uint32_t *sf = sv ? vk_glsl_to_spirv_ex(p->fi->msl, STAGE_FRAGMENT, "fs", &nf, &fs_spv_h) : NULL;""",
        """    uint64_t hs_t=m55_shader_begin();
    uint32_t *sv = vk_glsl_to_spirv_ex(p->vi->msl, STAGE_VERTEX, "vs", &nv, &vs_spv_h);
    m55_shader_end(HS_SPV_VS,hs_t,sv ? HS_OK : HS_FAIL);
    hs_t=sv ? m55_shader_begin() : 0;
    uint32_t *sf = sv ? vk_glsl_to_spirv_ex(p->fi->msl, STAGE_FRAGMENT, "fs", &nf, &fs_spv_h) : NULL;
    if(sv) m55_shader_end(HS_SPV_FS,hs_t,sf ? HS_OK : HS_FAIL);""")
replace("    p->vi = maxwell_translate_bounded((const uint8_t *)(uintptr_t)p->code[0], p->cmax[0], p->const_bytes[0], STAGE_VERTEX, &p->vkey);",
        """    uint64_t hs_t=m55_shader_begin();
    p->vi = maxwell_translate_bounded((const uint8_t *)(uintptr_t)p->code[0], p->cmax[0], p->const_bytes[0], STAGE_VERTEX, &p->vkey);
    m55_shader_end(HS_TRANS_VS,hs_t,p->vi && p->vi->msl ? HS_OK : HS_FAIL);""")
replace("        p->fi = maxwell_translate_bounded((const uint8_t *)(uintptr_t)p->code[1], p->cmax[1], p->const_bytes[1], STAGE_FRAGMENT, &p->fkey);",
        """        hs_t=m55_shader_begin();
        p->fi = maxwell_translate_bounded((const uint8_t *)(uintptr_t)p->code[1], p->cmax[1], p->const_bytes[1], STAGE_FRAGMENT, &p->fkey);
        m55_shader_end(HS_TRANS_FS,hs_t,p->fi && p->fi->msl ? HS_OK : HS_FAIL);""")
replace("    cp->si = maxwell_translate((const uint8_t *)(uintptr_t)ss->code_addr, ss->const_offset ? ss->const_offset : 0x10000, STAGE_COMPUTE, &k);",
        """    uint64_t hs_t=m55_shader_begin();
    cp->si = maxwell_translate((const uint8_t *)(uintptr_t)ss->code_addr, ss->const_offset ? ss->const_offset : 0x10000, STAGE_COMPUTE, &k);
    m55_shader_end(HS_TRANS_CS,hs_t,cp->si && cp->si->msl ? HS_OK : HS_FAIL);""")
replace('    uint32_t *spv = vk_glsl_to_spirv(cp->si->msl, STAGE_COMPUTE, "cs", &n);',
        """    uint64_t hs_t=m55_shader_begin();
    uint32_t *spv = vk_glsl_to_spirv(cp->si->msl, STAGE_COMPUTE, "cs", &n);
    m55_shader_end(HS_SPV_CS,hs_t,spv ? HS_OK : HS_FAIL);""")
replace("    VkResult r = vkCreateGraphicsPipelines(g_vk.dev, g_vk.pcache, 1, &pi, NULL, &pipe);",
        """    uint64_t hs_t=m55_shader_begin();
    VkResult r = vkCreateGraphicsPipelines(g_vk.dev, g_vk.pcache, 1, &pi, NULL, &pipe);
    m55_shader_end(cache_only ? HS_PIPE_CACHE : HS_PIPE_FULL,hs_t,m55_shader_vk_result(r));""")
replace("    VkResult r = vkCreateComputePipelines(g_vk.dev, g_vk.pcache, 1, &ci, NULL, &cp->pipe);",
        """    hs_t=m55_shader_begin();
    VkResult r = vkCreateComputePipelines(g_vk.dev, g_vk.pcache, 1, &ci, NULL, &cp->pipe);
    m55_shader_end(HS_PIPE_CS,hs_t,m55_shader_vk_result(r));""")
# Count the original pending-build skip branches, not every generic skip.
replace("    if (cp && !atomic_load(&cp->p.state)) stat_skipped_building++;",
        "    if (cp && !atomic_load(&cp->p.state)) { stat_skipped_building++; m55_shader_record(HS_SKIP_CS,0,HS_OK); }")
replace("            if (sl_state == 0) { stat_skipped_building++; stat_skipped++; return; }",
        "            if (sl_state == 0) { stat_skipped_building++; m55_shader_record(HS_SKIP_CS,0,HS_OK); stat_skipped++; return; }")
replace("    if (pr && !atomic_load(&pr->state)) stat_skipped_building++;",
        "    if (pr && !atomic_load(&pr->state)) { stat_skipped_building++; m55_shader_record(HS_SKIP_SHADER,0,HS_OK); }")
replace('            if (sl_state == 0) { stat_skipped_building++; stat_skipped++; skip_note("shader"); return; }',
        '            if (sl_state == 0) { stat_skipped_building++; m55_shader_record(HS_SKIP_SHADER,0,HS_OK); stat_skipped++; skip_note("shader"); return; }')
replace('            stat_skipped_building++;\n            stat_skipped++;\n            skip_note("pipeline");',
        '            stat_skipped_building++;\n            m55_shader_record(HS_SKIP_COLLISION,0,HS_OK);\n            stat_skipped++;\n            skip_note("pipeline");')
replace("        if (!atomic_load(&pp->state)) stat_skipped_building++;",
        "        if (!atomic_load(&pp->state)) { stat_skipped_building++; m55_shader_record(HS_SKIP_PIPE,0,HS_OK); }")
# 14 is exactly mode 12 except new profiler. Keep all older modes.
replace('    if(!strcmp(diag,"12")) return 512;',
        '    if(!strcmp(diag,"12") || !strcmp(diag,"14")) return 512;')
old='diag && (!strcmp(diag, "1") || !strcmp(diag, "2") || !strcmp(diag, "3") || !strcmp(diag, "4") || !strcmp(diag, "5") || !strcmp(diag, "6") || !strcmp(diag, "7") || !strcmp(diag, "8") || !strcmp(diag, "9") || !strcmp(diag, "10") || !strcmp(diag, "11") || !strcmp(diag, "12") || !strcmp(diag, "13"))'
new=old[:-1]+' || !strcmp(diag, "14"))'
if s.count(old)!=2: raise RuntimeError("Unexpected V9.9 exec diag anchors")
s=s.replace(old,new)
replace('!strcmp(diag, "12") || !strcmp(diag, "13"));',
        '!strcmp(diag, "12") || !strcmp(diag, "13") || !strcmp(diag, "14"));')
replace('!strcmp(diag,"12") || !strcmp(diag,"13"))) return M55_SUB_MID;',
        '!strcmp(diag,"12") || !strcmp(diag,"13") || !strcmp(diag,"14"))) return M55_SUB_MID;')
replace('!strcmp(h_diag,"12") || !strcmp(h_diag,"13")) && vk_driver_is_turnip();',
        '!strcmp(h_diag,"12") || !strcmp(h_diag,"13") || !strcmp(h_diag,"14")) && vk_driver_is_turnip();')
replace('!strcmp(h_diag,"12") || !strcmp(h_diag,"13"));',
        '!strcmp(h_diag,"12") || !strcmp(h_diag,"13") || !strcmp(h_diag,"14"));')
replace('(!strcmp(diag,"2") || !strcmp(diag,"11") || !strcmp(diag,"12"));',
        '(!strcmp(diag,"2") || !strcmp(diag,"11") || !strcmp(diag,"12") || !strcmp(diag,"14"));')
replace("    m55_sub_slots=m55_sub_limit(h_diag);",
        r"""    m55_sub_slots=m55_sub_limit(h_diag);
    atomic_store_explicit(&m55_shader_profile,h_diag && !strcmp(h_diag,"14"),memory_order_relaxed);
    if(h_enable) LOG("[M55 V9.9] shader phase profiler %d\n",(int)atomic_load(&m55_shader_profile));""")
replace("[M55 V9.8] session diag","[M55 V9.9] session diag")
# Assert intact original synchronization and shader scheduling.
for a in ("vk_wait_seq(s->seq);","cq_resolve_done(s->seq);",
          "m55_pool_writable(slots[k].seq, done, pending)",
          "if (cache_only) pi.flags |= VK_PIPELINE_CREATE_FAIL_ON_PIPELINE_COMPILE_REQUIRED_BIT;",
          "schedule_pipeline_build(pp, keep);",
          "if (keep) wait_built_job(&pp->state, NULL, pp, pp->k.prog ? pp->k.prog->code[1] : 0);",
          "pthread_mutex_unlock(&translate_lock);"):
    if a not in s: raise RuntimeError("V9.9 invariant missing: "+a)
# Compile exact telemetry helper with minimal clock/log/Vulkan stubs.
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <assert.h>
#include <stdio.h>
typedef int VkResult;
enum {VK_SUCCESS=0,VK_PIPELINE_COMPILE_REQUIRED=1000297000};
#define LOG(...) printf(__VA_ARGS__)
static uint64_t tick=100;
static uint64_t plat_now_ns(void) { return ++tick; }
"""+helper+r"""
int main(void) {
    assert(m55_shader_begin()==0);
    m55_shader_record(HS_WAIT,30,HS_OK);
    assert(atomic_load(&m55_shader_stats[HS_WAIT].calls)==0);
    atomic_store(&m55_shader_profile,true);
    uint64_t t=m55_shader_begin();
    m55_shader_end(HS_PIPE_CACHE,t,m55_shader_vk_result(VK_PIPELINE_COMPILE_REQUIRED));
    m55_shader_end(HS_PIPE_FULL,m55_shader_begin(),m55_shader_vk_result(-1));
    m55_shader_record(HS_SKIP_SHADER,0,HS_OK);
    assert(atomic_load(&m55_shader_stats[HS_PIPE_CACHE].required)==1);
    assert(atomic_load(&m55_shader_stats[HS_PIPE_CACHE].ns)==1);
    assert(atomic_load(&m55_shader_stats[HS_PIPE_FULL].fail)==1);
    assert(atomic_load(&m55_shader_stats[HS_SKIP_SHADER].calls)==1);
    m55_shader_report("test");
    for(unsigned i=0;i<HS_COUNT;i++) assert(!atomic_load(&m55_shader_stats[i].calls));
    assert(m55_shader_vk_result(VK_SUCCESS)==HS_OK);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"shader.c"
    exe=Path(td)/"shader"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
replace(old,new)
p.write_text(s)
p=root/"runtime/platform/android.c"
s=p.read_text()
replace('strcmp(diag,"12") && strcmp(diag,"13") &&',
        'strcmp(diag,"12") && strcmp(diag,"13") && strcmp(diag,"14") &&')
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-3])")','mode.matches("([1-9]|1[0-4])")')
replace('botwrecomp-V9.8-diag','botwrecomp-V9.9-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.8"','versionName = "0.6.4-beta-m55-v9.9"')
replace("versionCode = 103","versionCode = 104")
p.write_text(s)
print("PASS: V9.9 shader phase counters, result classification, reset and unchanged policy anchors")
