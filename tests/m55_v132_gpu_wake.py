#!/usr/bin/env python3
"""V13.2: selective wakeups in the existing GPU fence waiter. No GPU marker."""
from pathlib import Path
import sys
import subprocess
import tempfile

root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def once(old,new):
    global s
    if s.count(old)!=1:
        raise RuntimeError("V13.2 unexpected anchor: "+old)
    s=s.replace(old,new,1)

# The earliest armed target is a conservative lower bound on sleeping clients.
# On broadcast, all current sleepers are released; unfinished ones re-arm
# under the same mutex before sleeping again. Timeout/spurious wake can leave
# a stale LOWER target, causing an extra broadcast, never a missed wake.
helper=r"""
typedef struct {
    bool armed;
    uint64_t min;
} M55FenceWake;
static inline void m55_fence_arm(M55FenceWake *w,uint64_t target) {
    if(!w->armed || target<w->min) w->min=target;
    w->armed=true;
}
static inline bool m55_fence_notify(M55FenceWake *w,uint64_t done) {
    if(!w->armed || done<w->min) return false;
    w->armed=false;
    return true;
}
"""
state=r"""
// V13.2: all wake state and counters below are protected by sw_m.
// Enable before creating the waiter, immutable thereafter.
static bool m55_gpu_eco;
static bool m55_gpu_idle;
static M55FenceWake m55_gpu_wake;
static uint64_t m55_gpu_subs,m55_gpu_signals,m55_gpu_done,m55_gpu_bcasts;
static void m55_gpu_wake_report(void) {
    if(!m55_gpu_eco || pthread_mutex_trylock(&sw_m)) return;
    uint64_t a=m55_gpu_subs,b=m55_gpu_signals,c=m55_gpu_done,d=m55_gpu_bcasts;
    pthread_mutex_unlock(&sw_m);
    LOG("[M55 V13.2 GPU] cumulative submissions %llu signals %llu completions %llu broadcasts %llu\n",
        (unsigned long long)a,(unsigned long long)b,(unsigned long long)c,(unsigned long long)d);
}
"""
once("static _Atomic uint64_t sw_submitted;",
     "static _Atomic uint64_t sw_submitted;\n"+helper+state)
once("        while ((done = atomic_load(&done_cached)) >= atomic_load(&sw_submitted)) pthread_cond_wait(&sw_cv, &sw_m);",
r"""        while ((done = atomic_load(&done_cached)) >= atomic_load(&sw_submitted)) {
            if(m55_gpu_eco) m55_gpu_idle=true;
            pthread_cond_wait(&sw_cv, &sw_m);
            if(m55_gpu_eco) m55_gpu_idle=false;
        }""")
once("            done_note(want);\n            pthread_cond_broadcast(&done_cv);",
r"""            done_note(want);
            if(!m55_gpu_eco) pthread_cond_broadcast(&done_cv);
            else {
                m55_gpu_done++;
                if(m55_fence_notify(&m55_gpu_wake,atomic_load(&done_cached))) {
                    m55_gpu_bcasts++;
                    pthread_cond_broadcast(&done_cv);
                }
            }""")
once("            pthread_t th;\n            if (pthread_create(&th, NULL, seq_waiter, NULL)) seq_thread = 0;",
r"""#ifdef __ANDROID__
            const char *eco=getenv("LARECOMP_M55_GPU_ECO");
            m55_gpu_eco=seq_fences_on && vk_driver_is_turnip() && (!eco || strcmp(eco,"0"));
#endif
            pthread_t th;
            if (pthread_create(&th, NULL, seq_waiter, NULL)) {
                seq_thread=0;
                m55_gpu_eco=false;
            }""")
once("            else pthread_detach(th);\n            LOG(\"[vk] GPU progress:",
r"""            else pthread_detach(th);
            LOG("[M55 V13.2 GPU] selective fence wake %d (Turnip fence path only)\n",(int)m55_gpu_eco);
            LOG("[vk] GPU progress:""")
once("    atomic_store(&sw_submitted, s);\n    pthread_cond_signal(&sw_cv);",
r"""    atomic_store(&sw_submitted, s);
    if(!m55_gpu_eco) pthread_cond_signal(&sw_cv);
    else {
        m55_gpu_subs++;
        if(m55_gpu_idle) {
            m55_gpu_signals++;
            pthread_cond_signal(&sw_cv);
        }
    }""")
once("    while (atomic_load(&done_cached) < seq && !seq_thread_broken && r != ETIMEDOUT) r = pthread_cond_timedwait(&done_cv, &sw_m, &until);",
r"""    while (atomic_load(&done_cached) < seq && !seq_thread_broken && r != ETIMEDOUT) {
        if(m55_gpu_eco) m55_fence_arm(&m55_gpu_wake,seq);
        r = pthread_cond_timedwait(&done_cv, &sw_m, &until);
    }""")
# Retain unconditional wake on device error; no fence reset/reuse,
# command buffer, timeline, timeout or completion-value changes.
once("    stat_draws = stat_skipped = stat_passes = stat_dispatches = stat_dchained = stat_flushes = stat_wait_ns = 0;",
     "    m55_gpu_wake_report();\n    stat_draws = stat_skipped = stat_passes = stat_dispatches = stat_dchained = stat_flushes = stat_wait_ns = 0;")
for anchor in (
    "seq_thread_broken = true;\n            pthread_cond_broadcast(&done_cv);",
    "vkWaitForFences(g_vk.dev, 1, &seq_fence[want % SEQ_FENCES], VK_TRUE, 1000000000ull)",
    "if (seq > SEQ_FENCES && !seq_wait_done(seq - SEQ_FENCES)) return VK_NULL_HANDLE;",
    "vkResetFences(g_vk.dev, 1, &f);",
    "VkResult sr = vkQueueSubmit2(g_vk.queue, 1, &si, submit_fence);",
    "seq_submitted(submit_seq);",
    "bool ok = atomic_load(&done_cached) >= seq;",
    # V8.3 already replaced the upstream single-line success branch with
    # a guarded block; keep its completion and retirement semantics intact.
    "if (r == VK_SUCCESS) {\n        done_note(seq);\n        cq_resolve_done(seq);\n#ifdef __ANDROID__\n        gcopy_retire(seq);\n#endif\n    } else {",
    "if (r == VK_TIMEOUT) FATAL(",
    "else if (r == VK_ERROR_DEVICE_LOST) FATAL(",
):
    assert anchor in s,anchor

# Test actual threshold helper with deterministic cases and real pthread
# waiters, including staggered targets, spurious wakes and error wake.
test=r"""
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include <pthread.h>
#include <time.h>
#include <errno.h>
"""+helper+r"""
static pthread_mutex_t m=PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t cv=PTHREAD_COND_INITIALIZER;
static M55FenceWake wake;
static uint64_t done;
static bool broken;
static unsigned ready,finished;
typedef struct {uint64_t target; bool expect_error;} Arg;
static void *client(void *p) {
    Arg *a=p;
    struct timespec until;
    timespec_get(&until,TIME_UTC);
    until.tv_sec+=5;
    pthread_mutex_lock(&m);
    ready++;
    while(done<a->target && !broken) {
        m55_fence_arm(&wake,a->target);
        int rc=pthread_cond_timedwait(&cv,&m,&until);
        assert(rc==0);
    }
    assert(a->expect_error ? broken && done<a->target : done>=a->target);
    finished++;
    pthread_mutex_unlock(&m);
    return 0;
}
int main(void) {
    M55FenceWake w={0};
    assert(!m55_fence_notify(&w,100));
    m55_fence_arm(&w,10);m55_fence_arm(&w,20);m55_fence_arm(&w,5);
    assert(!m55_fence_notify(&w,4));
    assert(m55_fence_notify(&w,5));assert(!m55_fence_notify(&w,20));
    m55_fence_arm(&w,20);assert(m55_fence_notify(&w,20));
    for(unsigned round=0;round<64;round++) {
        pthread_t t[8];Arg args[8];
        done=0;ready=0;finished=0;broken=false;wake=(M55FenceWake){0};
        for(unsigned i=0;i<8;i++) {
            args[i]=(Arg){(i==7)?999:1+((i*7+round)%23),i==7};
            assert(!pthread_create(&t[i],0,client,&args[i]));
        }
        for(;;) {
            pthread_mutex_lock(&m);
            if(ready==8) {pthread_mutex_unlock(&m);break;}
            pthread_mutex_unlock(&m);
            struct timespec pause={0,100000};nanosleep(&pause,0);
        }
        for(uint64_t n=1;n<=24;n++) {
            pthread_mutex_lock(&m);
            done=n;
            if(m55_fence_notify(&wake,done) || n%5==0) pthread_cond_broadcast(&cv);
            pthread_mutex_unlock(&m);
            struct timespec pause={0,100000};nanosleep(&pause,0);
        }
        pthread_mutex_lock(&m);broken=true;pthread_cond_broadcast(&cv);pthread_mutex_unlock(&m);
        for(unsigned i=0;i<8;i++) assert(!pthread_join(t[i],0));
        assert(finished==8);
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"fence.c";exe=Path(td)/"fence"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-D_POSIX_C_SOURCE=200809L","-Wall","-Wextra","-Werror","-pthread",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True,timeout=30)
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v13.1"','versionName = "0.6.4-beta-m55-v13.2"')
once("versionCode = 133","versionCode = 134")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once("botwrecomp-V13.1-diag","botwrecomp-V13.2-diag")
p.write_text(s)
print("PASS: V13.2 fence wake threshold and 512 pthread client waits; Vulkan synchronization anchors retained")
