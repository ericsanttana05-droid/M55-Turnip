#!/usr/bin/env python3
"""FD644 hybrid render-mode policy on top of Build 13; leave upstream safety gates unchanged."""
from pathlib import Path
import sys
import subprocess
import tempfile
p = Path(sys.argv[1]) / "src/freedreno/vulkan/tu_autotune.cc"
s = p.read_text()
for before, after in [["tu_autotune::config_t\ntu_autotune::get_env_config()","static bool m55_hybrid_gmem(uint64_t chip, const char *algo_env, std::string_view configured,\n                           const char *flags_env)\n{\n   return chip == 0x06060201 && !algo_env && !flags_env &&\n          (configured.empty() || configured == \"bandwidth\");\n}\n\ntu_autotune::config_t\ntu_autotune::get_env_config()"],["      /* M55 Build 12: prefer GMEM on FD644 only. Preserve explicit\n       * environment overrides and non-bandwidth application profiles.\n       * Keep all existing render-mode safety checks intact.\n       */\n      if (!algo_str && (algo_strv.empty() || algo_strv == \"bandwidth\") &&\n          device->physical_device->dev_id.chip_id == 0x06060201) {\n         algo_strv = \"prefer_gmem\";\n         mesa_logi(\"M55 Build 12: FD644 prefer_gmem\");\n      }\n","      /* Build 14: use the existing BIG_GMEM flag with bandwidth autotuning.\n       * Respect explicit algorithm/flag overrides and non-bandwidth drirc profiles.\n       */\n      const bool hybrid = m55_hybrid_gmem(device->physical_device->dev_id.chip_id,\n         algo_str, algo_strv, os_get_option(\"TU_AUTOTUNE_FLAGS\"));\n      if (hybrid) {\n         algo_strv = \"bandwidth\";\n         mesa_logi(\"M55 Build 14: FD644 hybrid bandwidth + big_gmem\");\n      }\n"],["      assert(static_cast<uint8_t>(mod_flags) == mod_flags);","      if (hybrid)\n         mod_flags |= static_cast<uint32_t>(mod_flag::BIG_GMEM) & supported_mod_flags;\n\n      assert(static_cast<uint8_t>(mod_flags) == mod_flags);"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected Build 13 anchor: " + before)
    s = s.replace(before, after)
assert 'config.test(mod_flag::BIG_GMEM) && rp_state->drawcall_count >= 10' in s
assert 'return forced("Too few draws to tune", default_mode);' in s
assert 'return forced("VK_COMMAND_BUFFER_USAGE_SIMULTANEOUS_USE_BIT", default_mode);' in s
helper = "static bool m55_hybrid_gmem(uint64_t chip, const char *algo_env, std::string_view configured,\n                           const char *flags_env)\n{\n   return chip == 0x06060201 && !algo_env && !flags_env &&\n          (configured.empty() || configured == \"bandwidth\");\n}\n"
test = r"""
#include <stdint.h>
#include <string_view>
#include <cassert>
""" + helper + r"""
int main() {
    const uint64_t chip = 0x06060201;
    assert(m55_hybrid_gmem(chip,nullptr,"",nullptr));
    assert(m55_hybrid_gmem(chip,nullptr,"bandwidth",nullptr));
    assert(!m55_hybrid_gmem(chip,"prefer_gmem","prefer_gmem",nullptr));
    assert(!m55_hybrid_gmem(chip,nullptr,"profiled",nullptr));
    assert(!m55_hybrid_gmem(chip,nullptr,"bandwidth",""));
    assert(!m55_hybrid_gmem(chip,nullptr,"bandwidth","tune_small"));
    assert(!m55_hybrid_gmem(0x06060300,nullptr,"bandwidth",nullptr));
}
"""
with tempfile.TemporaryDirectory() as td:
    cpp = Path(td)/"policy.cc"
    exe = Path(td)/"policy"
    cpp.write_text(test)
    subprocess.run(["c++","-std=c++17","-Wall","-Wextra","-Werror",str(cpp),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
print("PASS: FD644 hybrid GMEM policy and explicit overrides")
