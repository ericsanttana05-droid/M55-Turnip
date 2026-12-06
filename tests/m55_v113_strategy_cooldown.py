#!/usr/bin/env python3
"""V11.3: strategy-aware admission for full-copy UBO snapshots."""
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
        raise RuntimeError("Unexpected V11.3 anchor (%d matches): %s"%(s.count(old),old))
    s=s.replace(old,new,1)
def extend_mode(text):
    text,n=re.subn(r'(!?)strcmp\((diag|h_diag),(\s*)"22"\)',lambda m:
        '('+m.group(0)+(' || !' if m[1] else ' && ')+'strcmp('+m[2]+','+m[3]+'"23"))',text)
    if not n: raise RuntimeError("V11.3 missing mode 22 checks")
    return text
s=extend_mode(s)
# The old policy remains exact for modes 17 and 22. Mode 23 uses the
# same window and cooldown, but successful full writes count as useful.
# Busy or unavailable allocations still count as failures.
helper=r"""
static bool m55_pool_strategy_credit(bool success_policy,unsigned n) {
    return success_policy || m55_pool_high_yield(n);
}
"""
replace("static bool m55_full_copy,m55_memory_compare;",
        helper+"static bool m55_full_copy,m55_memory_compare,m55_success_cooldown;")
replace('        LOG("[M55 V11.2 MEMORY] full_copy %d matched_timing %d\\n",(int)m55_full_copy,(int)m55_memory_compare);',
r"""        m55_success_cooldown=m55_full_copy && diag && !strcmp(diag,"23");
        LOG("[M55 V11.3 MEMORY] full_copy %d matched_timing %d success_cooldown %d\n",
            (int)m55_full_copy,(int)m55_memory_compare,(int)m55_success_cooldown);""")
a=s.index("static bool m55_pool_try(uint64_t addr, VkSpan *out) {")
b=s.index("\n}\n",a)+3
part=s[a:b]
if part.count("m55_pool_result(false);")!=2:
    raise RuntimeError("V11.3 unexpected failure paths")
if part.count("m55_pool_result(m55_pool_high_yield(n));")!=1:
    raise RuntimeError("V11.3 missing successful update observation")
old_part=part
part=part.replace("m55_pool_result(m55_pool_high_yield(n));",
                  "m55_pool_result(m55_pool_strategy_credit(m55_success_cooldown,n));")
# Enforce that the only change within the pool update itself is the
# policy credit after publication and accounting. No writable gate,
# fallback, copy, allocation or retirement code changes.
if part.replace("m55_pool_result(m55_pool_strategy_credit(m55_success_cooldown,n));",
                "m55_pool_result(m55_pool_high_yield(n));")!=old_part:
    raise RuntimeError("V11.3 pool update changed")
s=s[:a]+part+s[b:]
replace('        LOG("[M55 HORIZON MEMORY INTELLIGENCE] full_copy %d calls',
r"""        LOG("[M55 HORIZON MEMORY POLICY] success_cooldown %d window %u cooldown %u\n",
            (int)m55_success_cooldown,(unsigned)M55_POOL_WINDOW,(unsigned)M55_POOL_COOLDOWN);
        LOG("[M55 HORIZON MEMORY INTELLIGENCE] full_copy %d calls""")
replace("[M55 V11.2] session diag","[M55 V11.3] session diag")
for x in ("if (!m55_pool_admit(&m55_pool_policy)) {",
          "m55_pool_writable(slots[k].seq, done, pending)",
          "return pending && (!last || (last < pending && last <= done));",
          "m55_pool_slots[k] = (M55PoolSlot){pending, addr};",
          "*out = (VkSpan){m55_pool_buf, off, dst};",
          "stat_upload_bytes += n;",
          "m55_pool_policy = (M55PoolPolicy){0};",
          "unsigned n = m55_full_copy ? m55_full_update(dst,src) : m55_fine_apply(dst, src, plan);",
          'm55_full_copy=diag && (!strcmp(diag,"22") || !strcmp(diag,"23")) && vk_driver_is_turnip();',
          'offset_mode=mode && vk_driver_is_turnip() ? (!strcmp(mode,"19") ? 2 : !strcmp(mode,"18") ? 1 : 0) : 0;',
          "VK_MEMORY_PROPERTY_HOST_COHERENT_BIT",
          "if (in_pass && !st.rt_dirty) return;",
          'if (!no_barrier && AB("nobarrier") != 1) vk_full_barrier(cb);',
          "if (keys[i].seq == seq && keys[i].h1 == h1 && keys[i].h2 == h2)",
          "gpu_busy_total += ns;","q->out[k][1] = delivered;"):
    if x not in s: raise RuntimeError("V11.3 invariant missing: "+x)
# Compile exact existing policy helpers and the new strategy helper.
a=s.index("typedef struct { unsigned attempts, partial, remaining; } M55PoolPolicy;")
b=s.index("static bool m55_pool_matches",a)
policy=s[a:b]
a=s.index("static bool m55_pool_high_yield(unsigned n) {")
b=s.index("\n}\n",a)+3
yield_helper=s[a:b]
# Read the actual production constants rather than duplicating a policy.
constants=[]
for name in ("M55_POOL_SIZE","M55_POOL_WINDOW","M55_POOL_COOLDOWN"):
    m=re.search(r'\b'+name+r'\s*=\s*(\d+)\b',s)
    if not m: raise RuntimeError("V11.3 missing constant "+name)
    constants.append(name+"="+m.group(1))
test="#include <stdbool.h>\n#include <assert.h>\nenum { "+",".join(constants)+" };\n"+policy+yield_helper+helper+r"""
int main(void) {
    M55PoolPolicy legacy={0}, full={0};
    // Legacy full-copy hits its original cooldown; new policy stays open
    // for multiple consecutive successful windows.
    for(unsigned i=0;i<M55_POOL_WINDOW;i++) {
        assert(m55_pool_admit(&legacy));
        assert(m55_pool_observe(&legacy,m55_pool_strategy_credit(false,M55_POOL_SIZE))==(i+1==M55_POOL_WINDOW));
    }
    for(unsigned i=0;i<M55_POOL_COOLDOWN;i++) assert(!m55_pool_admit(&legacy));
    assert(m55_pool_admit(&legacy));
    for(unsigned i=0;i<4*M55_POOL_WINDOW;i++) {
        assert(m55_pool_admit(&full));
        assert(!m55_pool_observe(&full,m55_pool_strategy_credit(true,M55_POOL_SIZE)));
    }
    // Actual failures still trigger identical cooldown, then recovery.
    for(unsigned i=0;i<M55_POOL_WINDOW;i++) {
        assert(m55_pool_admit(&full));
        assert(m55_pool_observe(&full,false)==(i+1==M55_POOL_WINDOW));
    }
    for(unsigned i=0;i<M55_POOL_COOLDOWN;i++) assert(!m55_pool_admit(&full));
    assert(m55_pool_admit(&full));
    // Verify exact 5 percent boundary with mixed success and failure.
    unsigned threshold=(M55_POOL_WINDOW+19u)/20u;
    for(unsigned i=0;i<M55_POOL_WINDOW;i++)
        assert(!m55_pool_observe(&full,i<threshold && m55_pool_strategy_credit(true,M55_POOL_SIZE)));
    for(unsigned i=0;i<M55_POOL_WINDOW;i++)
        assert(m55_pool_observe(&full,i<threshold-1u && m55_pool_strategy_credit(true,M55_POOL_SIZE))==(i+1==M55_POOL_WINDOW));
    assert(m55_pool_strategy_credit(false,M55_POOL_SIZE/2u));
    assert(!m55_pool_strategy_credit(false,M55_POOL_SIZE/2u+1u));
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c=Path(td)/"policy.c";exe=Path(td)/"policy"
    c.write_text(test)
    subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror",str(c),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
for file in ("runtime/nvn/vulkan/device.c","runtime/platform/android.c"):
    p=root/file
    p.write_text(extend_mode(p.read_text()))
p=root/"android/botwrecompandroid/app/src/main/java/com/botwrecompandroid/BOTWRecompAndroidActivity.java"
s=p.read_text()
replace('mode.matches("([1-9]|1[0-9]|2[0-2])")','mode.matches("([1-9]|1[0-9]|2[0-3])")')
replace('botwrecomp-V11.2-diag','botwrecomp-V11.3-diag')
p.write_text(s)
p=root/"android/botwrecompandroid/app/build.gradle.kts"
s=p.read_text()
replace('versionName = "0.6.4-beta-m55-v11.2"','versionName = "0.6.4-beta-m55-v11.3"')
replace("versionCode = 117","versionCode = 118")
p.write_text(s)
print("PASS: V11.3 strategy-aware cooldown, legacy behavior, mixed failure threshold, recovery and unchanged pool update")
