#!/usr/bin/env python3
"""Rebase M55 identity and small stability fixes on the official 0.6.5-beta."""
from pathlib import Path
import subprocess
import tempfile
import sys

root = Path(sys.argv[1])
gradle = root / "android/botwrecompandroid/app/build.gradle.kts"
g = gradle.read_text()
a = g.index("    // Two packages of the same app,")
b = g.index("    externalNativeBuild {", a)
assert 'create("standard")' in g[a:b] and 'create("antutu")' in g[a:b]
gradle.write_text(g[:a]+g[b:])
shortcut = root / "android/botwrecompandroid/app/src/main/shortcuts.xml"
assert shortcut.read_text().count('android:targetPackage="@APPLICATION_ID@"') == 3
assert 'appId.set(v.applicationId)' in gradle.read_text()

for name, before, after, count in [["android/botwrecompandroid/app/build.gradle.kts","applicationId = \"com.botwrecomp.android\"","applicationId = \"com.botwrecomp.android.m55.v2\"",1],["android/botwrecompandroid/app/build.gradle.kts","versionName = \"0.6.5-beta\"","versionName = \"0.6.4-beta-m55-v8.3\"",1],["android/botwrecompandroid/app/build.gradle.kts","versionCode = 63","versionCode = 92",1],["android/botwrecompandroid/app/src/main/AndroidManifest.xml","android:label=\"${appLabel}\"","android:label=\"BOTWRecomp M55\"",1],["android/botwrecompandroid/settings.gradle.kts","mavenCentral()","maven { url = uri(\"https://maven-central.storage-download.googleapis.com/maven2/\") }",2],["android/botwrecompandroid/app/src/main/cpp/CMakeLists.txt","target_compile_options(main PRIVATE -O2 -g -fno-strict-aliasing","target_compile_options(main PRIVATE -O2 -mtune=cortex-a710 -g -fno-strict-aliasing",1],["runtime/nvn/vulkan/device.c","static void create_device(void) {","#ifdef __ANDROID__\nstatic void m55_cache_filename(char *out, size_t capacity, uint32_t vendor, uint32_t device,\n                               uint32_t driver, const uint8_t uuid[16]) {\n    static const char hex[] = \"0123456789abcdef\";\n    char id[33];\n    for (unsigned i = 0; i < 16; ++i) {\n        id[2*i] = hex[uuid[i] >> 4];\n        id[2*i+1] = hex[uuid[i] & 15];\n    }\n    id[32] = 0;\n    snprintf(out, capacity, \"cache/vk_pipelines_%08x_%08x_%08x_%s.bin\",\n             (unsigned)vendor, (unsigned)device, (unsigned)driver, id);\n}\nstatic char m55_pipeline_cache_path[128];\n#endif\n\nstatic void create_device(void) {",1],["runtime/nvn/vulkan/device.c","    FILE *fp = fopen(\"cache/vk_pipelines.bin\", \"rb\");","#ifdef __ANDROID__\n    m55_cache_filename(m55_pipeline_cache_path, sizeof m55_pipeline_cache_path,\n                       g_vk.props.vendorID, g_vk.props.deviceID, g_vk.props.driverVersion,\n                       g_vk.props.pipelineCacheUUID);\n    LOG(\"[M55 V7.0] pipeline cache namespace: %s\\n\", m55_pipeline_cache_path);\n    FILE *fp = fopen(m55_pipeline_cache_path, \"rb\");\n    if (!fp) fp = fopen(\"cache/vk_pipelines.bin\", \"rb\"); // legacy import still requires the upstream UUID check\n#else\n    FILE *fp = fopen(\"cache/vk_pipelines.bin\", \"rb\");\n#endif",1],["runtime/nvn/vulkan/device.c","        FILE *f = fopen(\"cache/vk_pipelines.bin.tmp\", \"wb\");\n        if (f) {\n            bool ok = fwrite(data, 1, sz, f) == sz;\n            fclose(f);\n            if (ok) { remove(\"cache/vk_pipelines.bin\"); rename(\"cache/vk_pipelines.bin.tmp\", \"cache/vk_pipelines.bin\"); }\n        }","#ifdef __ANDROID__\n        // A private temporary file prevents simultaneous saves from clobbering each other.\n        // Never unlink the previous good cache before the replacement is complete.\n        char tmp[160];\n        snprintf(tmp, sizeof tmp, \"%s.XXXXXX\", m55_pipeline_cache_path);\n        int fd = mkstemp(tmp);\n        if (fd >= 0) {\n            FILE *f = fdopen(fd, \"wb\");\n            if (f) {\n                bool ok = fwrite(data, 1, sz, f) == sz;\n                if (fclose(f) != 0) ok = false;\n                if (!ok || rename(tmp, m55_pipeline_cache_path) != 0) {\n                    unlink(tmp);\n                    LOG(\"[vk-cache] snapshot not published; previous cache retained\\n\");\n                }\n            } else { close(fd); unlink(tmp); }\n        }\n#else\n        FILE *f = fopen(\"cache/vk_pipelines.bin.tmp\", \"wb\");\n        if (f) {\n            bool ok = fwrite(data, 1, sz, f) == sz;\n            if (fclose(f) != 0) ok = false;\n            if (ok) { remove(\"cache/vk_pipelines.bin\"); rename(\"cache/vk_pipelines.bin.tmp\", \"cache/vk_pipelines.bin\"); }\n        }\n#endif",1],["runtime/nvn/vulkan/exec.c","static uint64_t ga_ring(uint64_t size) {\n    size = (size + 255) & ~255ull;\n    if (size > GA_SEG) return ~0ull;\n    if (ga_head / GA_SEG != (ga_head + size - 1) / GA_SEG || ga_head + size > GA_SIZE - 4096) {  // (the last 4 KB: GMISS)\n        ga_head = (ga_head / GA_SEG + 1) * GA_SEG;\n        if (ga_head >= GA_SIZE) ga_head = GA_RES;\n        uint64_t q = ga_seg_seq[ga_head / GA_SEG];\n        if (q >= vk_pending_seq()) return ~0ull;\n        if (q) vk_wait_seq(q);  // (the segment's last readers done)\n    }\n    uint64_t off = ga_head;\n    ga_head += size;\n    ga_seg_seq[off / GA_SEG] = vk_pending_seq();\n    return off;\n}","static uint64_t m55_arena_candidate(uint64_t head, uint64_t size) {\n    if (!size || size > GA_SEG) return ~0ull;\n    if (head / GA_SEG != (head + size - 1) / GA_SEG || head + size > GA_SIZE - 4096) {\n        head = (head / GA_SEG + 1) * GA_SEG;\n        if (head >= GA_SIZE || head + size > GA_SIZE - 4096) head = GA_RES;\n    }\n    return head;\n}\nstatic uint64_t ga_ring(uint64_t size) {\n    if (!size || size > GA_SEG) return ~0ull;\n    size = (size + 255) & ~255ull;\n    uint64_t off = m55_arena_candidate(ga_head, size);\n    if (off == ~0ull) return off;\n    if (off != ga_head || off % GA_SEG == 0) {\n        uint64_t q = ga_seg_seq[off / GA_SEG];\n        if (q >= vk_pending_seq()) return ~0ull;\n        if (q) vk_wait_seq(q);  // only reuse a segment after completion\n    }\n    ga_head = off + size;\n    ga_seg_seq[off / GA_SEG] = vk_pending_seq();\n    return off;\n}",1],["runtime/nvn/vulkan/exec.c","    if (r == VK_TIMEOUT) LOG(\"[vk] GPU did not finish submission %llu within 10 s (device lost?)\\n\", (unsigned long long)seq);\n    else if (r == VK_SUCCESS) done_note(seq), cq_resolve_done(seq);  // (the game reads its timing counters after waiting)\n#ifdef __ANDROID__\n    if (r == VK_SUCCESS) gcopy_retire(seq);\n#endif\n    else {\n        extern void vk_devlost_dump(void);\n        vk_devlost_dump();\n        vk_device_fault_report();\n        FATAL(\"vkWaitSemaphores: %d (device lost)\\n\", r);\n    }","    if (r == VK_SUCCESS) {\n        done_note(seq);\n        cq_resolve_done(seq);\n#ifdef __ANDROID__\n        gcopy_retire(seq);\n#endif\n    } else {\n        LOG(\"[M55 V7.0] GPU wait failed: target=%llu result=%d elapsed=%.1f ms\\n\",\n            (unsigned long long)seq, r, elapsed / 1e6);\n        extern void vk_devlost_dump(void);\n        vk_devlost_dump();\n        if (r == VK_ERROR_DEVICE_LOST) vk_device_fault_report();\n        if (r == VK_TIMEOUT) FATAL(\"GPU wait: VK_TIMEOUT (2), submission %llu did not complete within 10 s\\n\", (unsigned long long)seq);\n        else if (r == VK_ERROR_DEVICE_LOST) FATAL(\"GPU wait: VK_ERROR_DEVICE_LOST (-4)\\n\");\n        else FATAL(\"GPU wait: VkResult %d\\n\", r);\n    }",1]]:
    p = root / name
    s = p.read_text()
    if s.count(before) != count:
        raise RuntimeError("Unexpected 0.6.5-beta anchor: " + name + ": " + before)
    p.write_text(s.replace(before, after))

d = (root / "runtime/nvn/vulkan/device.c").read_text()
e = (root / "runtime/nvn/vulkan/exec.c").read_text()
cache = "static void m55_cache_filename(char *out, size_t capacity, uint32_t vendor, uint32_t device,\n                               uint32_t driver, const uint8_t uuid[16]) {\n    static const char hex[] = \"0123456789abcdef\";\n    char id[33];\n    for (unsigned i = 0; i < 16; ++i) {\n        id[2*i] = hex[uuid[i] >> 4];\n        id[2*i+1] = hex[uuid[i] & 15];\n    }\n    id[32] = 0;\n    snprintf(out, capacity, \"cache/vk_pipelines_%08x_%08x_%08x_%s.bin\",\n             (unsigned)vendor, (unsigned)device, (unsigned)driver, id);\n}\n"
ring = "static uint64_t m55_arena_candidate(uint64_t head, uint64_t size) {\n    if (!size || size > GA_SEG) return ~0ull;\n    if (head / GA_SEG != (head + size - 1) / GA_SEG || head + size > GA_SIZE - 4096) {\n        head = (head / GA_SEG + 1) * GA_SEG;\n        if (head >= GA_SIZE || head + size > GA_SIZE - 4096) head = GA_RES;\n    }\n    return head;\n}\n"
assert cache in d and ring in e
assert "vk_backend_cache_compatible(data" in d
assert "mkstemp(tmp)" in d and "rename(tmp, m55_pipeline_cache_path)" in d
assert "if (q >= vk_pending_seq()) return ~0ull;" in e
assert "seq_thread = e ? atoi(e) != 0 : vk_low_ram() || vk_driver_is_turnip() || vk_driver_is_mali();" in e
test = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define GA_SIZE (128ull << 20)
#define GA_RES (48ull << 20)
#define GA_SEG (8ull << 20)
""" + cache + ring + r"""
int main(void) {
    uint8_t uuid[16] = {0}, other[16] = {0};
    other[15] = 1;
    char a[128], b[128];
    m55_cache_filename(a, sizeof a, 0x5143, 0x6060201, 1, uuid);
    m55_cache_filename(b, sizeof b, 0x5143, 0x6060201, 2, uuid);
    assert(strcmp(a,b));
    m55_cache_filename(b, sizeof b, 0x5143, 0x6060201, 1, other);
    assert(strcmp(a,b));
    assert(strlen(a) < sizeof a);
    assert(m55_arena_candidate(GA_RES, 256) == GA_RES);
    assert(m55_arena_candidate(GA_SIZE - 4096, 256) == GA_RES);
    assert(m55_arena_candidate(GA_SIZE - GA_SEG, GA_SEG) == GA_RES);
    assert(m55_arena_candidate(GA_RES, 0) == UINT64_MAX);
    assert(m55_arena_candidate(GA_RES, GA_SEG + 1) == UINT64_MAX);
    for (uint64_t head = GA_RES; head <= GA_SIZE - 4096; head += 4096)
        for (uint64_t size = 256; size <= GA_SEG; size *= 2) {
            uint64_t p = m55_arena_candidate(head, size);
            assert(p >= GA_RES && p + size <= GA_SIZE - 4096);
            assert(p / GA_SEG == (p + size - 1) / GA_SEG);
        }
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / "test.c"
    exe = Path(tmp) / "test"
    c.write_text(test)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
print("PASS: exact 0.6.5-beta anchors, cache namespace and arena boundary policy")

# Apply the writeback selection after the V7.0 compatibility changes.
p = root / "runtime/nvn/vulkan/exec.c"
s = p.read_text()
before = "    WbEntry *e = &wb_ent[base + *next];\n    if (e->busy) {"
after = "    WbEntry *e = &wb_ent[base + *next];\n#ifdef __ANDROID__\n    // V7.1: prefer an already free slot in the same size class.\n    // wb_apply sorts by order, not slot. No early release or skipped wait.\n    if (e->busy && vk_driver_is_turnip()) {\n        static int scan = -1;\n        if (scan < 0) { const char *v = getenv(\"LARECOMP_M55_WB_SCAN\"); scan = !v || atoi(v) != 0; }\n        if (scan) for (int d = 1; d < count; d++) {\n            int k = (*next + d) % count;\n            if (!wb_ent[base + k].busy) {\n                *next = k;\n                e = &wb_ent[base + k];\n                break;\n            }\n        }\n    }\n#endif\n    if (e->busy) {"
assert s.count(before) == 1
p.write_text(s.replace(before, after))
print("PASS: bounded free-slot scan with existing completion and order checks")
