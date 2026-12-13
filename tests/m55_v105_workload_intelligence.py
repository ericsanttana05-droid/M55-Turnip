#!/usr/bin/env python3
"""V10.5 passive game/render workload and hitch instrumentation."""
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
        raise RuntimeError("Unexpected V10.5 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
helper=r"""
static unsigned m55_work_bin(uint64_t ns) {
    return ns<=16666667ull ? 0 : ns<=33333333ull ? 1 : ns<=50000000ull ? 2 : 3;
}
static unsigned m55_work_batch(uint64_t n) {
    return n<=1 ? 0 : n<=8 ? 1 : 2;
}
"""
replace("static unsigned m55_clock_relation(",helper+"static unsigned m55_clock_relation(")
replace("       H_PF_ORIG_30,H_PF_SHADOW_30,H_PF_ORIG_60,H_PF_SHADOW_60,H_COUNT };",
        """       H_PF_ORIG_30,H_PF_SHADOW_30,H_PF_ORIG_60,H_PF_SHADOW_60,
       H_WG_N,H_WG_HITCH,H_WG_WALL,H_WG_BLOCKED,H_WG_BLOCKED_N,H_WG_CPU,H_WG_CPU_N,H_WG_CPU_MISS,
       H_WG_WALL0,H_WG_WALL1,H_WG_WALL2,H_WG_WALL3,
       H_WG_CPU0,H_WG_CPU1,H_WG_CPU2,H_WG_CPU3,
       H_WR_N,H_WR_CPU_N,H_WR_CPU_MISS,H_WR_CPU,H_WR_WALL,H_WR_EXEC,H_WR_PRESENT,
       H_WR_FENCE,H_WR_CALL,H_WR_LISTS,H_WR_CPU0,H_WR_CPU1,H_WR_CPU2,H_WR_CPU3,
       H_WR_WALL0,H_WR_WALL1,H_WR_WALL2,H_WR_WALL3,
       H_WB_1,H_WB_2_8,H_WB_9,H_WB_OVER1,H_WB_OVER2_8,H_WB_OVER9,H_COUNT };""")
replace("#undef H\n}",
r"""    if(m55_gpu_on()) {
        LOG("[M55 HORIZON GAME WORK] windows %llu hitches %llu wall_ns %llu blocked_ns %llu blocked_valid %llu cpu_ns %llu cpu_valid %llu cpu_missing %llu wall_le60 %llu wall_le30 %llu wall_le20 %llu wall_gt20 %llu cpu_le60 %llu cpu_le30 %llu cpu_le20 %llu cpu_gt20 %llu\n",
            H(H_WG_N),H(H_WG_HITCH),H(H_WG_WALL),H(H_WG_BLOCKED),H(H_WG_BLOCKED_N),H(H_WG_CPU),H(H_WG_CPU_N),H(H_WG_CPU_MISS),
            H(H_WG_WALL0),H(H_WG_WALL1),H(H_WG_WALL2),H(H_WG_WALL3),H(H_WG_CPU0),H(H_WG_CPU1),H(H_WG_CPU2),H(H_WG_CPU3));
        LOG("[M55 HORIZON RENDER WORK] presents %llu cpu_valid %llu cpu_missing %llu cpu_ns %llu request_wall_ns %llu exec_ns %llu present_ns %llu fence_ns %llu call_ns %llu lists %llu cpu_le60 %llu cpu_le30 %llu cpu_le20 %llu cpu_gt20 %llu wall_le60 %llu wall_le30 %llu wall_le20 %llu wall_gt20 %llu\n",
            H(H_WR_N),H(H_WR_CPU_N),H(H_WR_CPU_MISS),H(H_WR_CPU),H(H_WR_WALL),H(H_WR_EXEC),H(H_WR_PRESENT),
            H(H_WR_FENCE),H(H_WR_CALL),H(H_WR_LISTS),H(H_WR_CPU0),H(H_WR_CPU1),H(H_WR_CPU2),H(H_WR_CPU3),
            H(H_WR_WALL0),H(H_WR_WALL1),H(H_WR_WALL2),H(H_WR_WALL3));
        LOG("[M55 HORIZON GPU BATCH] one %llu two_to_eight %llu nine_plus %llu over_wall_one %llu over_wall_two_to_eight %llu over_wall_nine_plus %llu\n",
            H(H_WB_1),H(H_WB_2_8),H(H_WB_9),H(H_WB_OVER1),H(H_WB_OVER2_8),H(H_WB_OVER9));
    }
#undef H
}""")
# All render counters are recorded via the existing atomic telemetry API.
replace("static void cq_resolve(int i) {",r"""#ifdef __ANDROID__
bool vk_m55_work_on(void) { return m55_gpu_on(); }
void vk_m55_render_work(uint64_t host,uint64_t wall,uint64_t cpu,bool valid,
                       uint64_t exec,uint64_t present,uint64_t fence,uint64_t call,uint64_t lists) {
    if(!m55_gpu_on()) return;
    static uint64_t samples,slow;
    m55_render_add(H_WR_N,1);
    m55_render_add(H_WR_WALL,wall);
    m55_render_add(H_WR_EXEC,exec);
    m55_render_add(H_WR_PRESENT,present);
    m55_render_add(H_WR_FENCE,fence);
    m55_render_add(H_WR_CALL,call);
    m55_render_add(H_WR_LISTS,lists);
    m55_render_add(H_WR_WALL0+m55_work_bin(wall),1);
    if(valid) {
        m55_render_add(H_WR_CPU_N,1);
        m55_render_add(H_WR_CPU,cpu);
        m55_render_add(H_WR_CPU0+m55_work_bin(cpu),1);
    } else m55_render_add(H_WR_CPU_MISS,1);
    bool hitch=wall>100000000ull || (valid && cpu>100000000ull);
    if((!(++samples&63u)) || (hitch && (++slow<=24 || !(slow&63u))))
        LOG("[M55 RENDER WORK SAMPLE] host_ns %llu present_sample %llu wall_ns %llu cpu_ns %llu cpu_valid %u exec_ns %llu present_ns %llu fence_ns %llu call_ns %llu lists %llu\n",
            (unsigned long long)host,(unsigned long long)samples,(unsigned long long)wall,
            (unsigned long long)cpu,(unsigned)valid,(unsigned long long)exec,(unsigned long long)present,
            (unsigned long long)fence,(unsigned long long)call,(unsigned long long)lists);
}
#endif

static void cq_resolve(int i) {""")
replace("                unsigned f=m55_pace_class(orig,shadow,raw,p);",
r"""                unsigned f=m55_pace_class(orig,shadow,raw,p);
                uint64_t npositive=cur.positive-prev.positive;
                unsigned batch=m55_work_batch(npositive);
                m55_render_add(H_WB_1+batch,1);
                if(f&8u) {
                    m55_render_add(H_WB_OVER1+batch,1);
                    static uint64_t over_samples;
                    if(++over_samples<=16 || !(over_samples&63u))
                        LOG("[M55 GPU BATCH SAMPLE] host_ns %llu wall_ns %llu raw_ns %llu original_ns %llu shadow_ns %llu positive %llu\n",
                            (unsigned long long)now,(unsigned long long)p,(unsigned long long)raw,
                            (unsigned long long)orig,(unsigned long long)shadow,(unsigned long long)npositive);
                }""")
replace("    if (first || p > 100000000ull) return;  // (loading, a hitch: not a pace)",
r"""#ifdef __ANDROID__
    if(m55_gpu_on()) {
        // Actual CPU consumed by the calling thread only. TLS avoids
        // subtracting CPU clocks belonging to different host threads.
        static _Thread_local uint64_t prev_cpu,prev_host;
        static _Thread_local bool have_cpu;
        static uint64_t samples,hitches;
        struct timespec ts;
        bool ok=clock_gettime(CLOCK_THREAD_CPUTIME_ID,&ts)==0;
        uint64_t cpu=ok ? (uint64_t)ts.tv_sec*1000000000ull+(uint64_t)ts.tv_nsec : 0;
        bool same_window=!first && prev_host==now-p;
        bool valid=same_window && ok && have_cpu && cpu>=prev_cpu;
        bool blocked_valid=same_window && wt<=p;
        uint64_t used=valid ? cpu-prev_cpu : 0;
        prev_cpu=cpu;prev_host=now;have_cpu=ok;
        if(!first) {
            m55_render_add(H_WG_N,1);
            m55_render_add(H_WG_WALL,p);
            if(blocked_valid) {
                m55_render_add(H_WG_BLOCKED,wt);
                m55_render_add(H_WG_BLOCKED_N,1);
            }
            m55_render_add(H_WG_WALL0+m55_work_bin(p),1);
            if(valid) {
                m55_render_add(H_WG_CPU_N,1);
                m55_render_add(H_WG_CPU,used);
                m55_render_add(H_WG_CPU0+m55_work_bin(used),1);
            } else m55_render_add(H_WG_CPU_MISS,1);
            bool hitch=p>100000000ull;
            if(hitch) m55_render_add(H_WG_HITCH,1);
            if((!(++samples&63u)) || (hitch && (++hitches<=24 || !(hitches&63u))))
                LOG("[M55 GAME WORK SAMPLE] host_ns %llu window %llu period_ns %llu blocked_ns %llu blocked_valid %u cpu_ns %llu cpu_valid %u hitch %u\n",
                    (unsigned long long)now,(unsigned long long)samples,(unsigned long long)p,
                    (unsigned long long)wt,(unsigned)blocked_valid,(unsigned long long)used,(unsigned)valid,(unsigned)hitch);
        }
    }
#endif
    if (first || p > 100000000ull) return;  // (loading, a hitch: not a pace)""")
replace("[M55 V10.4] session diag","[M55 V10.5] session diag")
for a in ("gpu_busy_total += ns;", "if (s1 > last_end) last_end = s1;",
          "vk_wait_seq(seq > s ? s : seq);","cq_resolve_done(s->seq);",
          "q->out[k][1] = delivered;","g_pace_gpu_ms = gpu / 1e6;",
          "plat_frame_work_gpu((uint64_t)(hint_busy * 1e6), no_gpu ? 0 : gpu, budget, (uint64_t)(game_busy * 1e6));"):
    if a not in s: raise RuntimeError("V10.5 invariant missing: "+a)
p.write_text(s)
# Instrument the already-measured request wall times. Read the real thread
# CPU clock once per present (not per command list). Never change frame_cpu.
p=root/"runtime/nvn/vulkan/async.c"
s=p.read_text()
replace("    bool cpu_timing = timing && atoi(timing) != 0;",
r"""    bool cpu_timing = timing && atoi(timing) != 0;
    extern bool vk_m55_work_on(void);
    extern void vk_m55_render_work(uint64_t,uint64_t,uint64_t,bool,uint64_t,uint64_t,uint64_t,uint64_t,uint64_t);
    uint64_t m55_req[4]={0},m55_lists=0,m55_prev_cpu=0;
    bool m55_have_cpu=false;""")
replace("        frame_work += elapsed;",
r"""        frame_work += elapsed;
        if(vk_m55_work_on()) {
            if(r.type>=REQ_EXEC && r.type<=REQ_CALL) m55_req[r.type]+=elapsed;
            if(r.type==REQ_EXEC) ++m55_lists;
            if(r.type==REQ_PRESENT) {
                struct timespec m55_ts;
                bool ok=clock_gettime(CLOCK_THREAD_CPUTIME_ID,&m55_ts)==0;
                uint64_t cpu=ok ? (uint64_t)m55_ts.tv_sec*1000000000ull+(uint64_t)m55_ts.tv_nsec : 0;
                bool valid=ok && m55_have_cpu && cpu>=m55_prev_cpu;
                vk_m55_render_work(plat_now_ns(),frame_work,valid ? cpu-m55_prev_cpu : 0,valid,
                    m55_req[REQ_EXEC],m55_req[REQ_PRESENT],m55_req[REQ_FENCE],m55_req[REQ_CALL],m55_lists);
                m55_prev_cpu=cpu;m55_have_cpu=ok;
                memset(m55_req,0,sizeof m55_req);m55_lists=0;
            }
        } else {
            m55_have_cpu=false;
            if(r.type==REQ_PRESENT) { memset(m55_req,0,sizeof m55_req);m55_lists=0; }
        }""")
for a in ("frame_cpu += cpu_timing ? render_cpu_ns() - cpu0 : elapsed;",
          "plat_render_work(frame_cpu, fps_mode_now() == 5 ? 8333333ull : 16666667ull);","q_head++;","q_done = r.id;"):
    if a not in s: raise RuntimeError("V10.5 async invariant missing: "+a)
p.write_text(s)
test="#include <stdint.h>\n#include <assert.h>\n"+helper+r"""
int main(void) {
    assert(m55_work_bin(0)==0 && m55_work_bin(16666667)==0);
    assert(m55_work_bin(16666668)==1 && m55_work_bin(33333333)==1);
    assert(m55_work_bin(33333334)==2 && m55_work_bin(50000000)==2);
    assert(m55_work_bin(50000001)==3 && m55_work_bin(UINT64_MAX)==3);
    assert(m55_work_batch(1)==0 && m55_work_batch(2)==1);
    assert(m55_work_batch(8)==1 && m55_work_batch(9)==2);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"work.c"
    exe=Path(td)/"work"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('botwrecomp-V10.4-diag','botwrecomp-V10.5-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v10.4"','versionName = "0.6.4-beta-m55-v10.5"')
replace("versionCode = 109","versionCode = 110")
p.write_text(s)
print("PASS: V10.5 workload classifications and original timing invariants")
