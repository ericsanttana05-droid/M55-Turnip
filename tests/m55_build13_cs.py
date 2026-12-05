#!/usr/bin/env python3
"""Apply and test the isolated Build 13 command-stream allocation policy."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
p = root / "src/freedreno/vulkan/tu_cmd_buffer.cc"
s = p.read_text()
for before, after in [["#include \"tu_cmd_buffer.h\"","#include \"tu_cmd_buffer.h\"\n#include <stdlib.h>\n#include <string.h>\n#include \"util/log.h\"\n\nstatic uint32_t\nm55_cs_initial_dwords(uint64_t chip_id, const char *backend, const char *override_value)\n{\n   return chip_id == 0x06060201 && backend && strcmp(backend, \"kgsl\") == 0 &&\n          !(override_value && strcmp(override_value, \"0\") == 0) ? 8192 : 4096;\n}\n"],["   tu_cs_init_ib1(&cmd_buffer->cs, device, TU_CS_MODE_GROW, 4096, \"cmd cs\");\n   tu_cs_init(&cmd_buffer->draw_cs, device, TU_CS_MODE_GROW, 4096, \"draw cs\");","   /* M55 Build 13: two frequently used streams start at 32 KiB on FD644/KGSL.\n    * BO growth, reset, reuse, submission and fence semantics remain upstream.\n    * M55_TURNIP_CS32=0 restores the Build 12 initial sizes.\n    */\n   const uint32_t m55_initial = m55_cs_initial_dwords(\n      device->physical_device->dev_id.chip_id,\n      device->physical_device->instance->knl->name, getenv(\"M55_TURNIP_CS32\"));\n   if (m55_initial == 8192)\n      mesa_logi_once(\"M55 Build 13: FD644/KGSL cmd/draw initial BOs 32 KiB\");\n   tu_cs_init_ib1(&cmd_buffer->cs, device, TU_CS_MODE_GROW, m55_initial, \"cmd cs\");\n   tu_cs_init(&cmd_buffer->draw_cs, device, TU_CS_MODE_GROW, m55_initial, \"draw cs\");"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected pinned Mesa anchor: " + before)
    s = s.replace(before, after)
helper = "static uint32_t\nm55_cs_initial_dwords(uint64_t chip_id, const char *backend, const char *override_value)\n{\n   return chip_id == 0x06060201 && backend && strcmp(backend, \"kgsl\") == 0 &&\n          !(override_value && strcmp(override_value, \"0\") == 0) ? 8192 : 4096;\n}\n"
assert helper in s
for name in ("tile_store_cs", "draw_epilogue_cs", "sub_cs", "pre_chain.draw_cs", "pre_chain.draw_epilogue_cs"):
    assert "tu_cs_init(&cmd_buffer->" + name in s
test = r"""
#include <stdint.h>
#include <string.h>
#include <assert.h>
""" + helper + r"""
int main() {
    assert(m55_cs_initial_dwords(0x06060201, "kgsl", nullptr) == 8192);
    assert(m55_cs_initial_dwords(0x06060201, "kgsl", "0") == 4096);
    assert(m55_cs_initial_dwords(0x06060201, "kgsl", "1") == 8192);
    assert(m55_cs_initial_dwords(0x06060201, "msm", nullptr) == 4096);
    assert(m55_cs_initial_dwords(0x06060201, nullptr, nullptr) == 4096);
    assert(m55_cs_initial_dwords(0x06060300, "kgsl", nullptr) == 4096);
    assert(m55_cs_initial_dwords(0, "kgsl", nullptr) == 4096);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    c = Path(tmp) / "policy.cc"
    exe = Path(tmp) / "policy"
    c.write_text(test)
    subprocess.run(["c++", "-std=c++17", "-Wall", "-Wextra", "-Werror", str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
p.write_text(s)
print("PASS: FD644/KGSL command-stream initial sizes and rollback override")
