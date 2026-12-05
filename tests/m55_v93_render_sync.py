#!/usr/bin/env python3
"""V9.3: instrument the existing Vulkan synchronization and timestamp paths."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def replace(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("Unexpected V9.3 anchor: "+old)
    s=s.replace(old,new,1)

replace("static _Atomic uint64_t sw_submitted;",
r"""static _Atomic uint64_t sw_submitted;
#ifdef __ANDROID__
// Independent of the game's timestamps and of the full per-draw profiler.
// Keep all original fence, timeline, query and submission semantics.
enum { H_WAIT_CALL,H_WAIT_NS,H_WAIT_CACHED,H_WAIT_CACHED_NS,
       H_WAITER_CALL,H_WAITER_NS,H_WAITER_TIMEOUT,H_WAITER_ERROR,
       H_FENCE_CALL,H_FENCE_NS,H_SUBMIT_CALL,H_SUBMIT_NS,H_SUBMIT_PRESENT,H_SUBMIT_UPLOAD,
       H_Q_CREATE,H_Q_CREATE_FAIL,H_Q_START,H_Q_END,H_Q_OK,H_Q_NOTREADY,H_Q_ERROR,H_Q_ORDER,
       H_Q_GAME_OK,H_Q_GAME_FAIL,H_Q_BUSY_NS,H_Q_PACE_ZERO,H_Q_PACE_VALID,H_COUNT };
static _Atomic bool m55_render_diag;
static _Atomic uint64_t m55_render_stat[H_COUNT];
static inline bool m55_render_on(void) {
    return atomic_load_explicit(&m55_render_diag,memory_order_relaxed);
}
static inline void m55_render_add(unsigned k,uint64_t n) {
    atomic_fetch_add_explicit(&m55_render_stat[k],n,memory_order_relaxed);
}
static void m55_render_report(void) {
    if(!m55_render_on()) return;
    uint64_t v[H_COUNT];
    for(unsigned i=0;i<H_COUNT;i++)
        v[i]=atomic_exchange_explicit(&m55_render_stat[i],0,memory_order_relaxed);
#define H(i) ((unsigned long long)v[i])
    LOG("[M55 HORIZON WAIT] calls %llu ns %llu cached %llu cached_ns %llu waiter_calls %llu waiter_ns %llu waiter_timeout %llu waiter_error %llu\n",
        H(H_WAIT_CALL),H(H_WAIT_NS),H(H_WAIT_CACHED),H(H_WAIT_CACHED_NS),H(H_WAITER_CALL),H(H_WAITER_NS),H(H_WAITER_TIMEOUT),H(H_WAITER_ERROR));
    LOG("[M55 HORIZON SUBMIT] fence_calls %llu fence_ns %llu queue_calls %llu queue_ns %llu present %llu upload %llu\n",
        H(H_FENCE_CALL),H(H_FENCE_NS),H(H_SUBMIT_CALL),H(H_SUBMIT_NS),H(H_SUBMIT_PRESENT),H(H_SUBMIT_UPLOAD));
    LOG("[M55 HORIZON TIMESTAMP] create %llu create_fail %llu start %llu end %llu resolved %llu not_ready %llu error %llu order_invalid %llu game_ok %llu game_fail %llu busy_ns %llu pace_zero %llu pace_valid %llu\n",
        H(H_Q_CREATE),H(H_Q_CREATE_FAIL),H(H_Q_START),H(H_Q_END),H(H_Q_OK),H(H_Q_NOTREADY),H(H_Q_ERROR),H(H_Q_ORDER),H(H_Q_GAME_OK),H(H_Q_GAME_FAIL),H(H_Q_BUSY_NS),H(H_Q_PACE_ZERO),H(H_Q_PACE_VALID));
#undef H
}
#endif""")
replace("        VkResult r;\n        if (seq_fences_on) r = vkWaitForFences",
"""        VkResult r;
#ifdef __ANDROID__
        bool h_on = m55_render_on();
        uint64_t h_start = h_on ? SDL_GetTicksNS() : 0;
#endif
        if (seq_fences_on) r = vkWaitForFences""")
replace("        if (r == VK_SUCCESS) {\n            pthread_mutex_lock(&sw_m);",
"""#ifdef __ANDROID__
        if (h_on) {
            m55_render_add(H_WAITER_CALL,1);
            m55_render_add(H_WAITER_NS,SDL_GetTicksNS()-h_start);
            if(r==VK_TIMEOUT) m55_render_add(H_WAITER_TIMEOUT,1);
            else if(r!=VK_SUCCESS) m55_render_add(H_WAITER_ERROR,1);
        }
#endif
        if (r == VK_SUCCESS) {
            pthread_mutex_lock(&sw_m);""")
replace("    uint64_t elapsed = SDL_GetTicksNS() - t0;\n    if (bench_on() && !already_done)",
"""    uint64_t elapsed = SDL_GetTicksNS() - t0;
#ifdef __ANDROID__
    if(m55_render_on()) {
        m55_render_add(H_WAIT_CALL,1);
        m55_render_add(H_WAIT_NS,elapsed);
        if(already_done) {
            m55_render_add(H_WAIT_CACHED,1);
            m55_render_add(H_WAIT_CACHED_NS,elapsed);
        }
    }
#endif
    if (bench_on() && !already_done)""")
# Report existing wait reasons without enabling expensive per-draw profiling.
replace("    stat_draws = stat_skipped = stat_passes = stat_dispatches = stat_dchained = stat_flushes = stat_wait_ns = 0;",
r"""#ifdef __ANDROID__
    if(m55_render_on()) {
        m55_render_report();
        LOG("[M55 HORIZON RENDER] draws %llu passes %llu dispatches %llu flushes %llu feedback_copies %llu\n",
            (unsigned long long)stat_draws,(unsigned long long)stat_passes,
            (unsigned long long)stat_dispatches,(unsigned long long)stat_flushes,
            (unsigned long long)stat_feedback_copies);
        if(!prof) {
            const char *reason[12]={0};
            uint64_t ns[12]={0},count[12]={0};
            pthread_mutex_lock(&wait_tab_lock);
            for(unsigned i=0;i<12;i++) {
                reason[i]=wait_tab[i].why;
                ns[i]=wait_tab[i].ns;
                count[i]=wait_tab[i].n;
            }
            memset(wait_tab,0,sizeof wait_tab);
            pthread_mutex_unlock(&wait_tab_lock);
            for(unsigned i=0;i<12 && reason[i];i++)
                LOG("[M55 HORIZON WAIT REASON] %s calls %llu ns %llu\n",reason[i],
                    (unsigned long long)count[i],(unsigned long long)ns[i]);
        }
    }
#endif
    stat_draws = stat_skipped = stat_passes = stat_dispatches = stat_dchained = stat_flushes = stat_wait_ns = 0;""")
replace("        VkResult sr = vkQueueSubmit2(g_vk.queue, 1, &si, seq_fence_for(submit_seq + 1));  // (the waiter thread's)",
"""#ifdef __ANDROID__
        bool h_on=m55_render_on();
        uint64_t h_start=h_on ? SDL_GetTicksNS() : 0;
#endif
        VkFence submit_fence=seq_fence_for(submit_seq + 1);
#ifdef __ANDROID__
        uint64_t h_queue=h_on ? SDL_GetTicksNS() : 0;
#endif
        VkResult sr = vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence);
#ifdef __ANDROID__
        if(h_on) {
            uint64_t h_end=SDL_GetTicksNS();
            m55_render_add(H_FENCE_CALL,1);
            m55_render_add(H_FENCE_NS,h_queue-h_start);
            m55_render_add(H_SUBMIT_CALL,1);
            m55_render_add(H_SUBMIT_NS,h_end-h_queue);
            if(wait || signal) m55_render_add(H_SUBMIT_PRESENT,1);
            if(s->upload_begun) m55_render_add(H_SUBMIT_UPLOAD,1);
        }
#endif""")
replace("                if (vkCreateQueryPool(g_vk.dev, &qi, NULL, &q->pool) != VK_SUCCESS) q->pool = VK_NULL_HANDLE;",
"""                VkResult qr=vkCreateQueryPool(g_vk.dev,&qi,NULL,&q->pool);
#ifdef __ANDROID__
                if(m55_render_on()) {
                    m55_render_add(H_Q_CREATE,1);
                    if(qr!=VK_SUCCESS) {
                        m55_render_add(H_Q_CREATE_FAIL,1);
                        LOG("[M55 HORIZON TIMESTAMP CREATE] result %d\\n",(int)qr);
                    }
                }
#endif
                if(qr!=VK_SUCCESS) q->pool=VK_NULL_HANDLE;""")
replace("            if (q->pool) vkCmdWriteTimestamp2(s->main, VK_PIPELINE_STAGE_2_NONE, q->pool, CQ_MAX);  // (the start)",
"""            if(q->pool) {
                vkCmdWriteTimestamp2(s->main,VK_PIPELINE_STAGE_2_NONE,q->pool,CQ_MAX);
                if(m55_render_on()) m55_render_add(H_Q_START,1);
            }""")
replace("        vkCmdWriteTimestamp2(s->main, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, cq[cur_sub].pool, CQ_MAX + 1);",
"""        vkCmdWriteTimestamp2(s->main, VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, cq[cur_sub].pool, CQ_MAX + 1);
        if(m55_render_on()) m55_render_add(H_Q_END,1);""")
replace("        VkResult result = vkGetQueryPoolResults(g_vk.dev, q->pool, CQ_MAX, 2, sizeof se, se, 8, VK_QUERY_RESULT_64_BIT);",
"""        VkResult result = vkGetQueryPoolResults(g_vk.dev, q->pool, CQ_MAX, 2, sizeof se, se, 8, VK_QUERY_RESULT_64_BIT);
        if(m55_render_on()) {
            if(result==VK_SUCCESS) {
                m55_render_add(H_Q_OK,1);
                if(se[1]<=se[0]) m55_render_add(H_Q_ORDER,1);
            } else if(result==VK_NOT_READY) m55_render_add(H_Q_NOTREADY,1);
            else m55_render_add(H_Q_ERROR,1);
        }""")
replace("                gpu_busy_total += ns;",
"""                gpu_busy_total += ns;
                if(m55_render_on()) m55_render_add(H_Q_BUSY_NS,ns);""")
replace("    VkResult result = vkGetQueryPoolResults(g_vk.dev, q->pool, 0, q->n, sizeof t, t, 8, VK_QUERY_RESULT_64_BIT);",
"""    VkResult result = vkGetQueryPoolResults(g_vk.dev, q->pool, 0, q->n, sizeof t, t, 8, VK_QUERY_RESULT_64_BIT);
#ifdef __ANDROID__
    if(m55_render_on()) m55_render_add(result==VK_SUCCESS ? H_Q_GAME_OK : H_Q_GAME_FAIL,1);
#endif""")
replace("        g_pace_gpu_ms = gpu / 1e6;",
"""        g_pace_gpu_ms = gpu / 1e6;
        if(m55_render_on()) m55_render_add(gpu ? H_Q_PACE_VALID : H_Q_PACE_ZERO,1);""")
replace("void vk_exec_init(void) {\n    prof = getenv(\"LARECOMP_VK_PROF\") != NULL;",
r"""void vk_exec_init(void) {
    prof = getenv("LARECOMP_VK_PROF") != NULL;
#ifdef __ANDROID__
    const char *h_diag=getenv("LARECOMP_M55_DIAG");
    bool h_enable=h_diag && h_diag[0]>='1' && h_diag[0]<='5' && h_diag[1]=='\0';
    atomic_store_explicit(&m55_render_diag,h_enable,memory_order_relaxed);
    if(h_enable) LOG("[M55 V9.3] render diagnostics on; counter_mode %d timestamp_compute_graphics %u period_ns %.6f full_prof %d\n",
        vk_counter_mode(),(unsigned)g_vk.props.limits.timestampComputeAndGraphics,
        (double)g_vk.props.limits.timestampPeriod,prof);
#endif""")
# Do not change timestamp recovery policy before diagnosing missing readings.
# Verify that the actual modified renderer retains the critical calls and flags.
for anchor in ("vkWaitForFences(g_vk.dev, 1, &seq_fence[want % SEQ_FENCES]",
               "vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence)",
               "vkGetQueryPoolResults(g_vk.dev, q->pool, CQ_MAX, 2",
               "if (r == VK_SUCCESS) {",
               "m55_render_report();"):
    if anchor not in s: raise RuntimeError("V9.3 invariant missing: "+anchor)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v9.2"','versionName = "0.6.4-beta-m55-v9.3"')
replace("versionCode = 97","versionCode = 98")
p.write_text(s)
print("PASS: V9.3 exact telemetry anchors; original query/fence synchronization retained")
