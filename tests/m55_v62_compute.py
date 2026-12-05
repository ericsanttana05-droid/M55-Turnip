#!/usr/bin/env python3
"""V6.2: isolate native dispatch chaining and improve bounded diagnostics."""
from pathlib import Path
import subprocess
import tempfile
import sys

p = Path(sys.argv[1]) / "runtime/nvn/vulkan/exec.c"
s = p.read_text()
for before, after in [["static int dchain_env = -1;\nstatic bool dchain_ok(void) {\n    int ab = AB(\"dbar\");\n    if (ab >= 0) return ab == 1;\n    if (dchain_env < 0) dchain_env = !getenv(\"LARECOMP_VK_DISPATCH_CHAIN\") || atoi(getenv(\"LARECOMP_VK_DISPATCH_CHAIN\")) != 0;\n    return dchain_env;\n}","static bool m55_v62_chain_default(bool native_qcom, const char *override) {\n    return override ? atoi(override) != 0 : !native_qcom;\n}\nstatic int dchain_env = -1;\nstatic bool dchain_ok(void) {\n    int ab = AB(\"dbar\");\n    if (ab >= 0) return ab == 1;\n    if (dchain_env < 0) {\n        const char *e = getenv(\"LARECOMP_VK_DISPATCH_CHAIN\");\n        bool native = m55_legacy_qcom();\n        dchain_env = m55_v62_chain_default(native, e);\n        if (native)\n            LOG(\"[M55 V6.2] native compute chaining=%s (%s); existing full barriers retained\\n\",\n                dchain_env ? \"on\" : \"off\", e ? \"explicit override\" : \"native default\");\n    }\n    return dchain_env;\n}"],["    dl_note(\"dispatch %ux%ux%u cs %llx gmem %d\", gx, gy, gz, (unsigned long long)st.program->stages[5].code_addr, cp->si->uses_gmem);","    dl_note(\"dispatch %ux%ux%u cs %llx local=%ux%ux%u map=%u store=%u chained=%u\",\n            gx, gy, gz, (unsigned long long)st.program->stages[5].code_addr,\n            cp->local[0], cp->local[1], cp->local[2],\n            (unsigned)cp->si->uses_gmem_map, (unsigned)cp->si->uses_gmem_store, (unsigned)chained);"],["    wait_account(SDL_GetTicksNS() - t0);","    const char *m55_wait_reason = wait_why ? wait_why : \"other\";\n    wait_account(SDL_GetTicksNS() - t0);"],["        LOG(\"[M55 V6.1] GPU wait failed: target=%llu accepted=%llu cached-done=%llu result=%d elapsed=%.1f ms\\n\",\n            (unsigned long long)seq, (unsigned long long)atomic_load(&submit_seq),\n            (unsigned long long)atomic_load(&done_cached), r, elapsed / 1e6);","        LOG(\"[M55 V6.2] GPU wait failed: target=%llu accepted=%llu cached-done=%llu result=%d elapsed=%.1f ms reason=%s\\n\",\n            (unsigned long long)seq, (unsigned long long)atomic_load(&submit_seq),\n            (unsigned long long)atomic_load(&done_cached), r, elapsed / 1e6, m55_wait_reason);"],["enum { M55_V61_TRACE_COUNT = 256 };","enum { M55_V61_TRACE_COUNT = 512 };"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected V6.1 anchor: " + before)
    s = s.replace(before, after)
helper = "static bool m55_v62_chain_default(bool native_qcom, const char *override) {\n    return override ? atoi(override) != 0 : !native_qcom;\n}\n"
assert helper in s
assert "bool chained = dchain && cb == dchain_cb && dchain_ok();" in s
assert "else vk_full_barrier(cb);" in s
assert "limit = e && !strcmp(e, \"0\") ? 0 : 3;" in s
test = r"""
#include <assert.h>
int main(void) {
    assert(!m55_v62_chain_default(true, NULL));
    assert(m55_v62_chain_default(false, NULL));
    for (int native = 0; native < 2; ++native) {
        assert(!m55_v62_chain_default(native, "0"));
        assert(m55_v62_chain_default(native, "1"));
        assert(m55_v62_chain_default(native, "2"));
        assert(!m55_v62_chain_default(native, ""));
    }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / "test.c"
    exe = Path(tmp) / "test"
    c.write_text("#include <stdbool.h>\n#include <stdlib.h>\n" + helper + test)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
p.write_text(s)
print("PASS: native dispatch chain default/override policy and exact V6.1 anchors")
