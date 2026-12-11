#!/usr/bin/env python3
"""V10.0: opt-in compute metadata cache and SyncWait distance telemetry."""
from pathlib import Path
import subprocess
import tempfile
import sys
root=Path(sys.argv[1])
def replace(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("Unexpected V10.0 anchor: "+old)
    s=s.replace(old,new,1)
p=root/"runtime/nvn/vulkan/shader_meta_cache.h"
s=p.read_text()
# Keep graphics key/version unchanged. Compute has no SPH header, and
# maxwell_translate() passes const_size=0; mirror its bounded scan.
keyhelper=r"""
static inline bool m55_cs_stage_key(const uint8_t *blob,size_t bound,const ShaderKey *key,
                                    const uint64_t *flags,size_t nflags,const char *build_id,
                                    uint64_t *h1out,uint64_t *h2out) {
    if(!blob || !key || !flags || !build_id || !h1out || !h2out ||
       !bound || bound>0x80000 || bound%8) return false;
    size_t n=bound/8,end=0;
    for(size_t i=0;i<n;i++) {
        uint64_t w;
        memcpy(&w,blob+i*8,8);
        if(i%4==0) continue;
        if((w&0xfff0000000000000ull)==0xe240000000000000ull &&
            mw_sbits(w,20,24)==-8 && end) break;
        if(!w && i>4) break;
        end=i+1;
    }
    if(!end) return false;
    uint64_t a=0x4d35354353313030ull,b=0x9e3779b97f4a7c15ull;
    mw_mix_u32(&a,&b,MW_META_VERSION);
    mw_mix_u32(&a,&b,STAGE_COMPUTE);
    mw_mix_bytes(&a,&b,build_id,strlen(build_id));
    mw_mix_u64(&a,&b,bound);
    mw_mix_u64(&a,&b,nflags);
    for(size_t i=0;i<nflags;i++) mw_mix_u64(&a,&b,flags[i]);
    ShaderKey k=*key;
    memset(k.pad_,0,sizeof k.pad_);
    mw_mix_bytes(&a,&b,&k,sizeof k);
    mw_mix_u64(&a,&b,end);
    mw_mix_bytes(&a,&b,blob,end*8);
    a^=a>>32; b^=b>>32;
    *h1out=a ? a : 1; *h2out=b ? b : 1;
    return true;
}
"""
replace("static inline bool mw_meta_exists(",keyhelper+"\nstatic inline bool mw_meta_exists(")
replace("    if (stage != STAGE_VERTEX && stage != STAGE_FRAGMENT) return false;",
        "    if (stage != STAGE_VERTEX && stage != STAGE_FRAGMENT && stage != STAGE_COMPUTE) return false;")
replace("(want_stage != STAGE_VERTEX && want_stage != STAGE_FRAGMENT))",
        "(want_stage != STAGE_VERTEX && want_stage != STAGE_FRAGMENT && want_stage != STAGE_COMPUTE))")
p.write_text(s)

p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
replace("HS_SKIP_PIPE,HS_SKIP_CS,HS_SKIP_COLLISION,HS_META_OK,HS_COUNT };",
        "HS_SKIP_PIPE,HS_SKIP_CS,HS_SKIP_COLLISION,HS_META_OK,HS_CS_HIT,HS_CS_MISS,HS_CS_STORE,HS_COUNT };")
replace('"skip_shader","skip_pipeline","skip_compute","skip_collision","meta_program_ok"};',
        '"skip_shader","skip_pipeline","skip_compute","skip_collision","meta_program_ok","compute_meta_hit","compute_meta_miss","compute_meta_store"};')
replace("static _Atomic bool m55_shader_profile;",
        "static _Atomic bool m55_shader_profile;\nstatic bool m55_compute_cache_on;")
replace("typedef struct { Prog p; ShaderInfo *si; VkPipeline pipe; uint32_t local[3]; uint64_t code_addr; bool warmed, warm_seen; } CsProg;",
        """typedef struct { Prog p; ShaderInfo *si; VkPipeline pipe; uint32_t local[3]; uint64_t code_addr; bool warmed, warm_seen;
    uint64_t m55_h1,m55_h2;
    uint32_t *m55_spv;
    size_t m55_words;
} CsProg;""")
replace("        if (cp->si) { free(cp->si->msl); cp->si->msl = NULL; }",
        """        if (cp->si) { free(cp->si->msl); cp->si->msl = NULL; }
        free(cp->m55_spv); cp->m55_spv=NULL;""")
replace("""    uint64_t hs_t=m55_shader_begin();
    uint32_t *spv = vk_glsl_to_spirv(cp->si->msl, STAGE_COMPUTE, "cs", &n);
    m55_shader_end(HS_SPV_CS,hs_t,spv ? HS_OK : HS_FAIL);
    free(cp->si->msl); cp->si->msl = NULL;""",
        """    uint64_t hs_t=0,spv_hash=0;
    uint32_t *spv=cp->m55_spv;
    cp->m55_spv=NULL;
    if(spv) n=cp->m55_words;
    else {
        hs_t=m55_shader_begin();
        spv=vk_glsl_to_spirv_ex(cp->si->msl, STAGE_COMPUTE, "cs", &n,&spv_hash);
        m55_shader_end(HS_SPV_CS,hs_t,spv ? HS_OK : HS_FAIL);
    }
    free(cp->si->msl); cp->si->msl = NULL;""")
# Persist metadata only after the pipeline has actually built successfully.
replace("    vkDestroyShaderModule(g_vk.dev, m, NULL);\n    free(spv);\n    signal_build_done(&cp->p.state,",
        """    if(r==VK_SUCCESS && spv_hash && cp->m55_h1 && cp->m55_h2 &&
       !atomic_load_explicit(&jobs_abort,memory_order_acquire)) {
        vk_shader_cache_ensure_dirs();
        uint64_t mt=m55_shader_begin();
        bool saved=mw_meta_store("cache/spirv",cp->m55_h1,cp->m55_h2,STAGE_COMPUTE,cp->si,spv_hash,false,0);
        m55_shader_end(HS_CS_STORE,mt,saved ? HS_OK : HS_FAIL);
    }
    vkDestroyShaderModule(g_vk.dev, m, NULL);
    free(spv);
    signal_build_done(&cp->p.state,""")
replace("    maxwell_free(cp->si);  // (cp->p.vi: the same)",
        "    free(cp->m55_spv);\n    maxwell_free(cp->si);  // (cp->p.vi: the same)")
replace("""    uint64_t hs_t=m55_shader_begin();
    cp->si = maxwell_translate((const uint8_t *)(uintptr_t)ss->code_addr, ss->const_offset ? ss->const_offset : 0x10000, STAGE_COMPUTE, &k);
    m55_shader_end(HS_TRANS_CS,hs_t,cp->si && cp->si->msl ? HS_OK : HS_FAIL);
    pthread_mutex_unlock(&translate_lock);
    cp->p.vi = cp->si;
    if (!cp->si->msl) {""",
r"""    // Capture the actual translator globals while holding its original lock.
    // Never assume graphics translation flags are identical to compute.
    if(m55_compute_cache_on && meta_cache_on() && ss->const_offset) {
        const uint64_t flags[]={
            current_trans_flags(STAGE_COMPUTE),g_vk.api,
            maxwell_gmem_base,maxwell_gmem_size,maxwell_no_int64,
            maxwell_gmem_map_all,maxwell_gmem_miss_log,maxwell_gmem_miss_stages,
            maxwell_brx_window,maxwell_static_stacks,maxwell_structured,maxwell_struct_skips,
            maxwell_no_switch,maxwell_no_local_struct,maxwell_native_half,
            maxwell_fast_minmax,maxwell_cb_window};
        uint64_t mt=m55_shader_begin();
        if(m55_cs_stage_key((const uint8_t *)(uintptr_t)ss->code_addr,ss->const_offset,
                           &k,flags,sizeof flags/sizeof flags[0],
                           MW_META_BUILD_ID ":m55-cs-v1",&cp->m55_h1,&cp->m55_h2)) {
            uint64_t sh=0;
            ShaderInfo *cached=mw_meta_load("cache/spirv",cp->m55_h1,cp->m55_h2,
                                          STAGE_COMPUTE,&sh,NULL,NULL);
            if(cached) cp->m55_spv=vk_spirv_load_cached(sh,&cp->m55_words);
            if(cp->m55_spv && cp->m55_words>=5 && cp->m55_spv[0]==0x07230203u) cp->si=cached;
            else {
                free(cp->m55_spv); cp->m55_spv=NULL;
                maxwell_free(cached);
            }
        }
        m55_shader_end(cp->si ? HS_CS_HIT : HS_CS_MISS,mt,HS_OK);
    }
    if(!cp->si) {
        uint64_t hs_t=m55_shader_begin();
        cp->si = maxwell_translate((const uint8_t *)(uintptr_t)ss->code_addr, ss->const_offset ? ss->const_offset : 0x10000, STAGE_COMPUTE, &k);
        m55_shader_end(HS_TRANS_CS,hs_t,cp->si && cp->si->msl ? HS_OK : HS_FAIL);
    }
    pthread_mutex_unlock(&translate_lock);
    cp->p.vi = cp->si;
    if (!cp->si->msl && !cp->m55_spv) {""")
replace('    save_glsl(cp->si->msl, ss->code_addr, "cs");',
        '    if(cp->si->msl) save_glsl(cp->si->msl, ss->code_addr, "cs");')
# Same SyncWait call and target; count elapsed host time by initial cached
# distance. Enable for both matched profiler modes, not for plain mode 12.
replace("       H_LIFE_MATCH_RETIRED,H_LIFE_MATCH_INFLIGHT,H_LIFE_MATCH_PENDING,H_LIFE_AGE_SUM,H_COUNT };",
        """       H_LIFE_MATCH_RETIRED,H_LIFE_MATCH_INFLIGHT,H_LIFE_MATCH_PENDING,H_LIFE_AGE_SUM,
       H_SW_D0,H_SW_D1_4,H_SW_D5P,H_SW_UNKNOWN,H_SW_NS0,H_SW_NS1_4,H_SW_NS5P,H_SW_NSUNKNOWN,H_COUNT };""")
replace("static _Atomic bool m55_render_diag;",
        "static _Atomic bool m55_render_diag;\nstatic _Atomic bool m55_sync_detail;")
replace("#undef H\n}",
        r"""    if(atomic_load_explicit(&m55_sync_detail,memory_order_relaxed))
        LOG("[M55 HORIZON SYNC DISTANCE] done_calls %llu near_calls %llu far_calls %llu unknown_calls %llu done_ns %llu near_ns %llu far_ns %llu unknown_ns %llu\n",
            H(H_SW_D0),H(H_SW_D1_4),H(H_SW_D5P),H(H_SW_UNKNOWN),
            H(H_SW_NS0),H(H_SW_NS1_4),H(H_SW_NS5P),H(H_SW_NSUNKNOWN));
#undef H
}""")
replace("    vk_wait_seq(seq > s ? s : seq);  // not submitted yet (other thread): everything submitted so far",
r"""#ifdef __ANDROID__
    bool hs_on=atomic_load_explicit(&m55_sync_detail,memory_order_relaxed);
    unsigned hs_bin=3;
    uint64_t hs_start=0;
    if(hs_on) {
        if(m55_pressure_known()) {
            uint64_t distance=m55_cached_depth(seq>s ? s : seq);
            hs_bin=distance==0 ? 0u : distance<=4 ? 1u : 2u;
        }
        hs_start=SDL_GetTicksNS();
    }
#endif
    vk_wait_seq(seq > s ? s : seq);  // not submitted yet (other thread): everything submitted so far
#ifdef __ANDROID__
    if(hs_on) {
        m55_render_add(H_SW_D0+hs_bin,1);
        m55_render_add(H_SW_NS0+hs_bin,SDL_GetTicksNS()-hs_start);
    }
#endif""")
# mode 15 shares mode 14's profiler and 32 MiB memory; cache only on Turnip.
replace('    if(!strcmp(diag,"12") || !strcmp(diag,"14")) return 512;',
        '    if(!strcmp(diag,"12") || !strcmp(diag,"14") || !strcmp(diag,"15")) return 512;')
old='diag && ('+' || '.join('!strcmp(diag, "%d")'%i for i in range(1,15))+')'
new=old[:-1]+' || !strcmp(diag, "15"))'
if s.count(old)!=2: raise RuntimeError("Unexpected V10.0 exec diag anchors")
s=s.replace(old,new)
replace('!strcmp(diag, "13") || !strcmp(diag, "14"));',
        '!strcmp(diag, "13") || !strcmp(diag, "14") || !strcmp(diag, "15"));')
replace('!strcmp(diag,"13") || !strcmp(diag,"14"))) return M55_SUB_MID;',
        '!strcmp(diag,"13") || !strcmp(diag,"14") || !strcmp(diag,"15"))) return M55_SUB_MID;')
replace('!strcmp(h_diag,"13") || !strcmp(h_diag,"14")) && vk_driver_is_turnip();',
        '!strcmp(h_diag,"13") || !strcmp(h_diag,"14") || !strcmp(h_diag,"15")) && vk_driver_is_turnip();')
replace('!strcmp(h_diag,"13") || !strcmp(h_diag,"14"));',
        '!strcmp(h_diag,"13") || !strcmp(h_diag,"14") || !strcmp(h_diag,"15"));')
replace('(!strcmp(diag,"2") || !strcmp(diag,"11") || !strcmp(diag,"12") || !strcmp(diag,"14"));',
        '(!strcmp(diag,"2") || !strcmp(diag,"11") || !strcmp(diag,"12") || !strcmp(diag,"14") || !strcmp(diag,"15"));')
replace('    atomic_store_explicit(&m55_shader_profile,h_diag && !strcmp(h_diag,"14"),memory_order_relaxed);',
r"""    bool h_shader=h_diag && (!strcmp(h_diag,"14") || !strcmp(h_diag,"15"));
    atomic_store_explicit(&m55_shader_profile,h_shader,memory_order_relaxed);
    atomic_store_explicit(&m55_sync_detail,h_shader,memory_order_relaxed);
    extern bool vk_driver_is_turnip(void);
    m55_compute_cache_on=h_diag && !strcmp(h_diag,"15") && vk_driver_is_turnip();
    if(h_enable) LOG("[M55 V10.0] compute cache %d sync detail %d\n",(int)m55_compute_cache_on,(int)h_shader);""")
replace("[M55 V9.9] session diag","[M55 V10.0] session diag")
for a in ("vk_wait_seq(seq > s ? s : seq);","vk_wait_seq(s->seq);","cq_resolve_done(s->seq);",
          "m55_pool_writable(slots[k].seq, done, pending)",
          "pthread_mutex_unlock(&translate_lock);","signal_build_done(&cp->p.state, r == VK_SUCCESS ? 1 : 2);",
          "VK_PIPELINE_CREATE_FAIL_ON_PIPELINE_COMPILE_REQUIRED_BIT"):
    if a not in s: raise RuntimeError("V10.0 invariant missing: "+a)
p.write_text(s)
# Real metadata header roundtrip and key sensitivity tests. Graphics key
# remains untouched. Include actual compute fields and payload validation.
test=r"""
#include <assert.h>
#include "shader_meta_cache.h"
int main(int argc,char **argv) {
    assert(argc==2);
    uint64_t code[8]={0,1,2,3,4,5,6,7};
    ShaderKey k={0}; k.glsl=1;
    uint64_t flags[2]={1,2},a,b,c,d;
    assert(m55_cs_stage_key((uint8_t*)code,sizeof code,&k,flags,2,"test",&a,&b));
    assert(m55_cs_stage_key((uint8_t*)code,sizeof code,&k,flags,2,"test",&c,&d));
    assert(a==c && b==d);
    code[1]^=1;
    assert(m55_cs_stage_key((uint8_t*)code,sizeof code,&k,flags,2,"test",&c,&d));
    assert(a!=c || b!=d); code[1]^=1;
    flags[1]=3;
    assert(m55_cs_stage_key((uint8_t*)code,sizeof code,&k,flags,2,"test",&c,&d));
    assert(a!=c || b!=d);flags[1]=2;
    k.soft_linear=1;
    assert(m55_cs_stage_key((uint8_t*)code,sizeof code,&k,flags,2,"test",&c,&d));
    assert(a!=c || b!=d); k.soft_linear=0;
    assert(!m55_cs_stage_key((uint8_t*)code,7,&k,flags,2,"test",&c,&d));
    ShaderInfo si={0};si.stage=STAGE_COMPUTE;si.uses_gmem=true;
    si.uses_gmem_store=true;si.uses_gmem_map=true;si.ntex=1;
    si.tex[0].is_image=true;si.cbuf_dynamic=8;si.cbuf_size[3]=65536;
    assert(mw_meta_store(argv[1],a,b,STAGE_COMPUTE,&si,123,false,0));
    uint64_t sh=0;
    ShaderInfo *v=mw_meta_load(argv[1],a,b,STAGE_COMPUTE,&sh,NULL,NULL);
    assert(v && sh==123 && v->stage==STAGE_COMPUTE && v->uses_gmem_store &&
           v->uses_gmem_map && v->uses_gmem && v->tex[0].is_image && v->cbuf_size[3]==65536);
    free(v);
    assert(!mw_meta_load(argv[1],a,b,STAGE_VERTEX,&sh,NULL,NULL));
    assert(!mw_meta_load(argv[1],a,b^1,STAGE_COMPUTE,&sh,NULL,NULL));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"compute.c"
    exe=Path(td)/"compute"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror","-I",str(root/"runtime/nvn/vulkan"),str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe),td],check=True)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
replace(old,new)
p.write_text(s)
p=root/"runtime/platform/android.c"
s=p.read_text()
replace('strcmp(diag,"13") && strcmp(diag,"14") &&','strcmp(diag,"13") && strcmp(diag,"14") && strcmp(diag,"15") &&')
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-4])")','mode.matches("([1-9]|1[0-5])")')
replace('botwrecomp-V9.9-diag','botwrecomp-V10.0-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.9"','versionName = "0.6.4-beta-m55-v10.0"')
replace("versionCode = 104","versionCode = 105")
p.write_text(s)
print("PASS: V10.0 compute key, metadata roundtrip, original sync and graphics cache gates")
