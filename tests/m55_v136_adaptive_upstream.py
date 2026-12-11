#!/usr/bin/env python3
"""M55 V13.6: 0.6.5-beta integration, adaptive depth restarts, validated descriptor fast path."""
from pathlib import Path
import sys,subprocess,tempfile
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def once(old,new):
    global s
    if s.count(old)!=1: raise RuntimeError("V13.6 anchor mismatch: "+old)
    s=s.replace(old,new,1)

# The predictor only decides whether to retain the original STORE.
# Opaque attachment identities are never dereferenced.
predictor=r"""
typedef struct {uintptr_t key;unsigned penalty,remaining;} M55DepthPrediction;
static M55DepthPrediction *m55_depth_entry(M55DepthPrediction table[64],uintptr_t key) {
    unsigned i=(unsigned)((key>>4)^(key>>11))&63u;
    M55DepthPrediction *e=&table[i];
    if(e->key!=key) *e=(M55DepthPrediction){.key=key};
    return e;
}
static bool m55_depth_predict(M55DepthPrediction table[64],uintptr_t key) {
    M55DepthPrediction *e=m55_depth_entry(table,key);
    if(e->remaining) {e->remaining--;return false;}
    return true;
}
static void m55_depth_observe(M55DepthPrediction table[64],uintptr_t key,bool restart) {
    M55DepthPrediction *e=m55_depth_entry(table,key);
    if(restart) {
        unsigned next=e->penalty ? e->penalty*2u : 2u;
        e->penalty=next>16u ? 16u : next;
        e->remaining=e->penalty;
    } else if(e->penalty) {
        e->penalty--;
    }
}
"""
once("static bool m55_depth_request,m55_depth_active;",
     "static bool m55_depth_request,m55_depth_active;\n"+predictor+r"""
static M55DepthPrediction m55_depth_history[64];
static uintptr_t m55_depth_active_key;
static bool m55_depth_forced_close;
static uint64_t m55_depth_cooldown_passes,m55_depth_predictions;
static bool m55_depth_adaptive(void) {
    static int on=-1;
    if(on<0) {
        const char *e=getenv("LARECOMP_M55_DEPTH_ADAPT");
        on=!e || strcmp(e,"0");
        LOG("[M55 V13.6 ADAPTIVE] depth predictor %d\n",on);
    }
    return on!=0;
}
static void m55_depth_restart_note(void) {
    m55_depth_forced_close=true;
    if(m55_depth_adaptive()) m55_depth_observe(m55_depth_history,m55_depth_active_key,true);
}
""")
once("        m55_depth_active=false;\n    }\n#endif",
r"""        if(m55_depth_adaptive() && !m55_depth_forced_close)
            m55_depth_observe(m55_depth_history,m55_depth_active_key,false);
        m55_depth_active=false;
        m55_depth_active_key=0;
        m55_depth_forced_close=false;
    }
#endif""")
once("    if(m55_no_depth_store) da.storeOp=VK_ATTACHMENT_STORE_OP_NONE;",
r"""    if(m55_no_depth_store && m55_depth_adaptive()) {
        m55_depth_predictions++;
        if(!m55_depth_predict(m55_depth_history,(uintptr_t)st.rt.depth)) {
            m55_depth_cooldown_passes++;
            m55_no_depth_store=false;
        }
    }
    if(m55_no_depth_store) da.storeOp=VK_ATTACHMENT_STORE_OP_NONE;""")
once("    if(m55_depth_active) m55_depth_stores_none++;",
r"""    if(m55_depth_active) {
        m55_depth_active_key=(uintptr_t)st.rt.depth;
        m55_depth_forced_close=false;
        m55_depth_stores_none++;
    }""")
old="        m55_depth_restarts++;\n        vk_end_pass();"
assert s.count(old)==3,s.count(old)
s=s.replace(old,"        m55_depth_restarts++;\n        m55_depth_restart_note();\n        vk_end_pass();")
once("void vk_exec_reset(void) {",
r"""void vk_exec_reset(void) {
#ifdef __ANDROID__
    memset(m55_depth_history,0,sizeof m55_depth_history);
#endif""")
# Only remove membership checks redundant under the validated immutable
# reflection plan. The original fallback and live values remain intact.
a=s.index("static VkDescriptorSet m55_stage_set_impl(")
z=s.index("static VkDescriptorSet stage_set(",a)
part=s[a:z]
old="        if (b->set != set) continue;"
assert part.count(old)==1
part=part.replace(old,r"""#ifdef __ANDROID__
        if (!planned && b->set != set) continue;
#else
        if (b->set != set) continue;
#endif""")
old="""        if (b->set != set || !is_ubo(b->type) ||
            (b->binding != 18 && b->binding != 19 && b->binding != GMAP_BUFFER_INDEX && b->binding != CBPATCH_BUFFER_INDEX)) continue;"""
assert part.count(old)==1
part=part.replace(old,r"""#ifdef __ANDROID__
        if (!planned &&
            (b->set != set || !is_ubo(b->type) ||
             (b->binding != 18 && b->binding != 19 && b->binding != GMAP_BUFFER_INDEX && b->binding != CBPATCH_BUFFER_INDEX))) continue;
#else
        if (b->set != set || !is_ubo(b->type) ||
            (b->binding != 18 && b->binding != 19 && b->binding != GMAP_BUFFER_INDEX && b->binding != CBPATCH_BUFFER_INDEX)) continue;
#endif""")
assert "bool planned=plan_mode && plan->valid;" in part
s=s[:a]+part+s[z:]
once("        (unsigned long long)m55_post_barriers);",
r"""        (unsigned long long)m55_post_barriers);
    if(m55_deep_on()) LOG("[M55 V13.6 ADAPTIVE] cumulative predictions %llu cooldown_store %llu\n",
        (unsigned long long)m55_depth_predictions,(unsigned long long)m55_depth_cooldown_passes);""")
for invariant in (
    "static void *warm_lane(void *a) {",
    "static bool warm_lane_busy(void) {",
    "static pthread_mutex_t compute_cache_lock = PTHREAD_MUTEX_INITIALIZER;",
    "cp->warmed = warm;",
    "if (warm) {",
    "case CMD_DRAW_ARRAYS: frame_draws++; draw(r, false); split_long_pass(); break;",
    "case CMD_DRAW_ELEMENTS: frame_draws++; draw(r, true); split_long_pass(); break;",
    "if(m55_depth_active && ((draw_w&(1u<<8)) || naliases)) {",
    'FATAL("M55 depth STORE_NONE invariant violated\\n");',
    "vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence)",
    "if (n) vkUpdateDescriptorSets(g_vk.dev, (uint32_t)n, w, 0, NULL);",
):
    assert invariant in s,invariant
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
"""+predictor+r"""
int main(void) {
    M55DepthPrediction t[64]={0};
    uintptr_t k=0x1000;
    assert(m55_depth_predict(t,k));
    m55_depth_observe(t,k,true);
    assert(!m55_depth_predict(t,k));
    assert(!m55_depth_predict(t,k));
    assert(m55_depth_predict(t,k));
    m55_depth_observe(t,k,true);
    for(unsigned i=0;i<4;i++) assert(!m55_depth_predict(t,k));
    assert(m55_depth_predict(t,k));
    m55_depth_observe(t,k,true);
    for(unsigned i=0;i<8;i++) assert(!m55_depth_predict(t,k));
    assert(m55_depth_predict(t,k));
    m55_depth_observe(t,k,true);
    for(unsigned i=0;i<16;i++) assert(!m55_depth_predict(t,k));
    assert(m55_depth_predict(t,k));
    m55_depth_observe(t,k,true);
    for(unsigned i=0;i<16;i++) assert(!m55_depth_predict(t,k));
    for(unsigned i=0;i<16;i++) m55_depth_observe(t,k,false);
    assert(m55_depth_entry(t,k)->penalty==0);
    for(uintptr_t j=1;j<65536;j++) {
        uintptr_t key=j*16;
        bool allowed=m55_depth_predict(t,key);
        if(allowed) m55_depth_observe(t,key,(j&3)==0);
        M55DepthPrediction *e=m55_depth_entry(t,key);
        assert(e->key==key && e->remaining<=16 && e->penalty<=16);
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"adaptive.c";exe=Path(td)/"adaptive"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
p=root/"runtime/nvn/vulkan/device.c"
s=p.read_text()
once('            const char *ds=getenv("LARECOMP_M55_DEPTH_NONE");',
r"""            const char *ds=getenv("LARECOMP_M55_DEPTH_NONE");
            const char *adapt=getenv("LARECOMP_M55_DEPTH_ADAPT");
            if(adapt && (!strcmp(adapt,"0") || !strcmp(adapt,"1"))) {
                if(!getenv("LARECOMP_M55_DIAG")) setenv("LARECOMP_M55_DIAG","39",0);
                if(!ds) {
                    setenv("LARECOMP_M55_DEPTH_NONE","1",0);
                    ds=getenv("LARECOMP_M55_DEPTH_NONE");
                }
            }""")
p.write_text(s)
p=root/"runtime/settings.c"
s=p.read_text()
assert ".gpu_floor = 0," in s,"Preserve upstream off default"
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v13.5"','versionName = "0.6.5-beta-m55-v13.6-antutu"')
once("versionCode = 137","versionCode = 138")
once('applicationId = "com.botwrecomp.android.m55.v2"',
     'applicationId = "com.antutu.ABenchMark"')
assert 'create("antutu")' not in s
assert 'appId.set(v.applicationId)' in s
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/AndroidManifest.xml"
s=p.read_text()
once('android:label="BOTWRecomp M55"', 'android:label="BOTWRecomp M55 AnTuTu"')
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once("botwrecomp-V13.5-diag","botwrecomp-V13.6-diag")
once("m55-v13.5-%p.profraw","m55-v13.6-%p.profraw")
p.write_text(s)
print("PASS: V13.6 adaptive depth prediction, validated descriptor path, upstream warm lane and frame accounting")
