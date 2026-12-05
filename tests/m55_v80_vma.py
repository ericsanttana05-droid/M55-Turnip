#!/usr/bin/env python3
"""M55 development VMA baseline, explicit rollback and existing-budget telemetry (Beta 55)."""
from pathlib import Path
import subprocess
import tempfile
import sys
root = Path(sys.argv[1])
for path, pairs in [["runtime/nvn/vulkan/device.c",[["static void create_device(void) {","#ifdef __ANDROID__\nstatic uint64_t m55_v80_block_size(bool low, bool turnip, const char *model, const char *value) {\n    if (low) return 32ull << 20;\n    if (!turnip || !model || strcmp(model, \"SM-M556B\")) return 0;\n    // Development baseline only on this phone and driver; explicit overrides win.\n    if (!value || !strcmp(value, \"64\")) return 64ull << 20;\n    if (!strcmp(value, \"128\")) return 128ull << 20;\n    return 0; // explicit 0/256 or invalid value: upstream default\n}\n#endif\nstatic void create_device(void) {"],["        if (vk_low_ram()) ai.preferredLargeHeapBlockSize = 32ull << 20;","        char model[PROP_VALUE_MAX] = \"\";\n        __system_property_get(\"ro.product.model\", model);\n        const char *block = getenv(\"LARECOMP_M55_VMA_BLOCK_MIB\");\n        bool low = vk_low_ram();\n        bool turnip = driver_props && driver.driverID == VK_DRIVER_ID_MESA_TURNIP;\n        ai.preferredLargeHeapBlockSize = m55_v80_block_size(low, turnip, model, block);\n        LOG(\"[M55 V8.0] VMA preferred block: %s; model %s; Turnip %d; low RAM %d\\n\",\n            ai.preferredLargeHeapBlockSize == (128ull << 20) ? \"128 MiB (opt-in)\" :\n            ai.preferredLargeHeapBlockSize == (64ull << 20) ? (block ? \"64 MiB (explicit)\" : \"64 MiB (M55 development default)\") :\n            low ? \"32 MiB (upstream Low RAM)\" : \"VMA default\", model, (int)turnip, (int)low);\n        const char *stats = getenv(\"LARECOMP_M55_VMA_STATS\");\n        LOG(\"[M55 V8.0] VMA telemetry: %s (existing budget snapshot; no detailed scan)\\n\",\n            stats && !strcmp(stats, \"1\") ? \"on\" : \"off\");"]]],["runtime/nvn/vulkan/exec.c",[["        for (uint32_t i = 0; i < mp->memoryHeapCount; i++) used += bud[i].usage;","        for (uint32_t i = 0; i < mp->memoryHeapCount; i++) used += bud[i].usage;\n#ifdef __ANDROID__\n        static int m55_v78_stats = -1;\n        if (m55_v78_stats < 0) {\n            const char *e = getenv(\"LARECOMP_M55_VMA_STATS\");\n            m55_v78_stats = e && !strcmp(e, \"1\");\n        }\n        if (m55_v78_stats) {\n            for (uint32_t i = 0; i < mp->memoryHeapCount; i++) {\n                const VmaStatistics *s = &bud[i].statistics;\n                uint64_t free_bytes = s->blockBytes >= s->allocationBytes ? s->blockBytes - s->allocationBytes : 0;\n                LOG(\"[M55 VMA] heap %u blocks %u allocations %u reserved %llu allocated %llu slack %llu usage %llu budget %llu bytes\\n\",\n                    (unsigned)i, (unsigned)s->blockCount, (unsigned)s->allocationCount,\n                    (unsigned long long)s->blockBytes, (unsigned long long)s->allocationBytes,\n                    (unsigned long long)free_bytes, (unsigned long long)bud[i].usage,\n                    (unsigned long long)bud[i].budget);\n            }\n        }\n#endif"]]]]:
    p = root / path
    s = p.read_text()
    for before, after in pairs:
        if s.count(before) != 1:
            raise RuntimeError("Unexpected VMA anchor: " + before)
        s = s.replace(before, after)
    p.write_text(s)
policy = "static uint64_t m55_v80_block_size(bool low, bool turnip, const char *model, const char *value) {\n    if (low) return 32ull << 20;\n    if (!turnip || !model || strcmp(model, \"SM-M556B\")) return 0;\n    // Development baseline only on this phone and driver; explicit overrides win.\n    if (!value || !strcmp(value, \"64\")) return 64ull << 20;\n    if (!strcmp(value, \"128\")) return 128ull << 20;\n    return 0; // explicit 0/256 or invalid value: upstream default\n}\n"
assert policy in (root/"runtime/nvn/vulkan/device.c").read_text()
test = """
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#include <assert.h>
""" + policy + r"""
int main(void) {
    const char *m = "SM-M556B";
    assert(m55_v80_block_size(false, true, m, NULL) == (64ull << 20));
    assert(m55_v80_block_size(false, false, m, NULL) == 0);
    assert(m55_v80_block_size(false, true, "SM-M556", NULL) == 0);
    assert(m55_v80_block_size(false, true, NULL, NULL) == 0);
    assert(m55_v80_block_size(false, true, m, "") == 0);
    assert(m55_v80_block_size(true, true, m, NULL) == (32ull << 20));
    assert(m55_v80_block_size(false, true, m, "0") == 0);
    assert(m55_v80_block_size(false, true, m, "256") == 0);
    assert(m55_v80_block_size(false, true, m, "64") == (64ull << 20));
    assert(m55_v80_block_size(false, true, m, "64x") == 0);
    assert(m55_v80_block_size(false, false, m, "64") == 0);
    assert(m55_v80_block_size(true, true, m, "64") == (32ull << 20));
    assert(m55_v80_block_size(false, true, "SM-M556", "64") == 0);
    assert(m55_v80_block_size(false, true, m, "128x") == 0);
    assert(m55_v80_block_size(false, true, m, "128") == (128ull << 20));
    assert(m55_v80_block_size(true, true, m, "128") == (32ull << 20));
    assert(m55_v80_block_size(true, false, NULL, NULL) == (32ull << 20));
    assert(m55_v80_block_size(false, false, m, "128") == 0);
    assert(m55_v80_block_size(false, true, "SM-M556", "128") == 0);
    assert(m55_v80_block_size(false, true, NULL, "128") == 0);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"vma.c"
    exe = Path(td)/"vma"
    c.write_text(test)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print("PASS: M55/Turnip-only development default, explicit rollback, Low RAM precedence, telemetry anchors")
