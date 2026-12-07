#!/usr/bin/env python3
"""V11.9: preserve V11.7 renderer, decouple mode17 policy from diagnostic mode28."""
from pathlib import Path
import re
import sys

root=Path(sys.argv[1])
p=root/"runtime/nvn/vulkan/exec.c"
s=p.read_text()
def once(old,new):
    global s
    assert s.count(old)==1, old
    s=s.replace(old,new,1)
once("static uint64_t stat_upload_bytes;",r"""static uint64_t stat_upload_bytes;
// Mode 28 is a release-style policy experiment, not a diagnostic mode.
static bool m55_quiet_stats(void) {
#ifdef __ANDROID__
    static _Atomic int quiet=-1;
    int q=atomic_load_explicit(&quiet,memory_order_relaxed);
    if(q<0) {
        const char *d=getenv("LARECOMP_M55_DIAG");
        q=d && !strcmp(d,"28");
        atomic_store_explicit(&quiet,q,memory_order_relaxed);
    }
    return q!=0;
#else
    return false;
#endif
}
static const char *m55_perf_mode(const char *mode) {
    if(mode && !strcmp(mode,"28")) {
#ifdef __ANDROID__
        extern bool vk_driver_is_turnip(void);
        return vk_driver_is_turnip() ? "17" : NULL;
#else
        return NULL;
#endif
    }
    return mode;
}
""")
# Rewrite only named policy assignments. Diagnostic predicates retain their original input.
def policy(pattern,var):
    global s
    m=list(re.finditer(pattern,s,re.M))
    assert len(m)==1,(pattern,len(m))
    old=m[0].group()
    assert re.search(r"\b"+var+r"\b",old),old
    new=re.sub(r"\b"+var+r"\b","m55_perf_mode("+var+")",old)
    s=s[:m[0].start()]+new+s[m[0].end():]
for name in ("m55_pool_enabled","m55_pool_active","m55_pool_refresh"):
    policy(r"^[ \t]*"+name+r"\s*=[^;]*\bdiag\b[^;]*;","diag")
policy(r"^[ \t]*m55_sub_slots\s*=\s*m55_sub_limit\(h_diag\);","h_diag")
policy(r"^[ \t]*bool adapt\s*=[^;]*\bh_diag\b[^;]*;","h_diag")
policy(r"^[ \t]*m55_compute_cache_on\s*=[^;]*\bh_diag\b[^;]*;","h_diag")
policy(r"^[ \t]*plan_mode\s*=[^;]*\bdiag\b[^;]*;","diag")
# Counters below are telemetry only; do not change sampling ordinals, adaptive
# policy observations, completion state, or any original engine counters.
names=r"(?:v72_(?:vertex_bytes|vertex_clean|vertex_full|arena_bytes|arena_reused)|v73_(?:set_hits|set_misses|second_hits|zero_saved|zero_uploaded|guest_bytes)|pool_(?:unavailable|busy|compared|partial|full|written|saved|spill_hits|spill_misses)|fine_(?:completion_ns|completion_calls|select_ns|select_samples|compare_ns|copy_ns|samples)|adaptive_(?:calls|bytes|samples|ns)|refresh_(?:checks|advances|seq_sum))"
pat=r"atomic_fetch_add_explicit\(&m55_"+names+r"(?:\[[^\]\n]+\])?,[^;\n]*memory_order_relaxed\);"
def guard(m):
    return "{ if (!m55_quiet_stats()) "+m.group(0)+" }"
s,n=re.subn(pat,guard,s)
assert n>=20,n
once("static void m55_pool_report(void) {","static void m55_pool_report(void) {\n    if(m55_quiet_stats()) return;")
# Keep V11.7 mode17 optional submission defaults (2ms); mode27 remains opt-in.
# No edits to any waits, barriers, cache keys, allocation gates or renderer algorithms.
assert 'm55_fusion=diag && !strcmp(diag,"24")' in s
assert 'm55_full_copy=diag && (!strcmp(diag,"22") || !strcmp(diag,"23"))' in s
assert 'if(elapsed>m55_sched_deadline(m55_sub_slots,base,depth)) return false;' in s
s=s.replace("[M55 V11.7] session diag","[M55 V11.9] session diag")
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
once('versionName = "0.6.4-beta-m55-v11.7"','versionName = "0.6.4-beta-m55-v11.9"')
once("versionCode = 122","versionCode = 124")
p.write_text(s)
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
once('mode.matches("([1-9]|1[0-9]|2[0-7])")','mode.matches("([1-9]|1[0-9]|2[0-8])")')
once("botwrecomp-V11.7-diag","botwrecomp-V11.9-diag")
p.write_text(s)
print("PASS: mode28 policy separation, "+str(n)+" telemetry counter guards, V11.7 synchronization and experimental modes retained")
