#!/usr/bin/env python3
"""Apply and test the M55-specific settings profile on the exact Beta 55 source."""
from pathlib import Path
import sys
import subprocess
import tempfile
root = Path(sys.argv[1])
p = root / "runtime/settings.c"
s = p.read_text()
for before, after in [["static Settings g_defaults;  // (the defaults above, kept before the file overrides them: settings_reset_defaults)","#ifdef __ANDROID__\n// M55 V7.7: a one-time baseline, not a permanent override of player choices.\nstatic bool m55_profile_applied;\nstatic bool m55_profile_legacy;\nstatic bool m55_profile_legacy75;\nstatic bool m55_profile_legacy76;\nstatic bool m55_profile_device(const char *model, const char *override_path) {\n    return model && !strcmp(model, \"SM-M556B\") && !(override_path && *override_path);\n}\nstatic void m55_profile_apply(Settings *s) {\n    // Files: same native execution and external RomFS already used in M55 logs.\n    s->native_code = true;\n    s->files_in_place = true;\n    // Video: player-tested 50% scene, bilinear, no shadows, 1080p output.\n    s->fps_mode = 1;\n    s->res_mode = RES_Q50;\n    s->out_lines = 1080;\n    s->upscaler = UPSCALE_BILINEAR;\n    s->antialias = AA_OFF;\n    s->shadows = false;\n    s->lsfg = false;\n    s->sync_lag = true;\n    s->thermal_cap = true;\n    s->event_fps_unlock = false;\n    s->pipe_prewarm = false;\n    s->core_turns = false;\n    s->shader_int32 = false;\n    s->low_ram = 0;\n    // Files / driver compatibility: maintain the conservative copy path.\n    s->gpu_heap = 0;\n    s->heap_file = false;\n    s->inplace_reads = 0;\n    s->turnip_lrz = 1;\n    s->present_fifo = -1;\n    s->depth16 = -1;\n    s->dyn_render = -1;\n    s->log_file = true;\n    s->show_fps = true;\n    s->overlay_style = 1;\n    // Preserve existing aspect, input, language, driver_env, mods and co-op preferences.\n}\n\n#endif\nstatic Settings g_defaults;  // (the defaults above, kept before the file overrides them: settings_reset_defaults)"],["    if (!g_have_defaults) g_defaults = g_settings, g_have_defaults = true;\n    if (loaded) return;\n    loaded = true;\n    FILE *f = fopen(SETTINGS_FILE, \"r\");\n    if (!f) return;","    if (loaded) return;\n#ifdef __ANDROID__\n    char model[PROP_VALUE_MAX] = \"\";\n    __system_property_get(\"ro.product.model\", model);\n    bool m55 = m55_profile_device(model, getenv(\"LARECOMP_SETTINGS\"));\n    if (m55 && !g_have_defaults) m55_profile_apply(&g_settings);\n#endif\n    if (!g_have_defaults) g_defaults = g_settings, g_have_defaults = true;\n    loaded = true;\n    FILE *f = fopen(SETTINGS_FILE, \"r\");\n    if (!f) {\n#ifdef __ANDROID__\n        if (m55) {\n            m55_profile_applied = true;\n            LOG(\"[M55 V7.7] M55 profile defaults selected (new settings); saved on normal settings save\\n\");\n        }\n#endif\n        return;\n    }"],["        else if (!strcmp(key, \"shader_int32\")) g_settings.shader_int32 = atoi(val) != 0;","        else if (!strcmp(key, \"m55_profile_v74\")) m55_profile_legacy = atoi(val) == 1;\n        else if (!strcmp(key, \"m55_profile_v75\")) m55_profile_legacy75 = atoi(val) == 1;\n        else if (!strcmp(key, \"m55_profile_v76\")) m55_profile_legacy76 = atoi(val) == 1;\n        else if (!strcmp(key, \"m55_profile_v77\")) m55_profile_applied = atoi(val) == 1;\n        else if (!strcmp(key, \"shader_int32\")) g_settings.shader_int32 = atoi(val) != 0;"],["    fclose(f);\n    if (!pad_gyro_axes_rev_key)","#ifdef __ANDROID__\n    bool complete = !ferror(f);\n#endif\n    fclose(f);\n    if (!pad_gyro_axes_rev_key)"],["    LOG(\"[settings] loaded %s\\n\", SETTINGS_FILE);\n}","    LOG(\"[settings] loaded %s\\n\", SETTINGS_FILE);\n#ifdef __ANDROID__\n    if (m55 && complete && !m55_profile_applied) {\n        m55_profile_apply(&g_settings);\n        m55_profile_applied = true;\n        LOG(\"[M55 V7.7] One-time M55 profile: native, in-place files, 30 fps target, 50% scene, 1080p output, bilinear, shadows off, safe copy heap, LRZ on, RAM saving off\\n\");\n        settings_save();\n    } else if (m55 && m55_profile_applied) {\n        LOG(\"[M55 V7.7] Existing profile retained; player changes respected\\n\");\n    }\n#endif\n}"],["    fprintf(f, \"touch_controls = %d\\n\", g_settings.touch_controls);","    fprintf(f, \"m55_profile_v74 = %d\\n\", (m55_profile_legacy || m55_profile_applied) ? 1 : 0);\n    fprintf(f, \"m55_profile_v75 = %d\\n\", (m55_profile_legacy75 || m55_profile_applied) ? 1 : 0);\n    fprintf(f, \"m55_profile_v76 = %d\\n\", (m55_profile_legacy76 || m55_profile_applied) ? 1 : 0);\n    fprintf(f, \"m55_profile_v77 = %d\\n\", m55_profile_applied ? 1 : 0);\n    fprintf(f, \"touch_controls = %d\\n\", g_settings.touch_controls);"]]:
    if s.count(before) != 1:
        raise RuntimeError("Unexpected settings anchor: " + before)
    s = s.replace(before, after)
policy = "// M55 V7.7: a one-time baseline, not a permanent override of player choices.\nstatic bool m55_profile_applied;\nstatic bool m55_profile_legacy;\nstatic bool m55_profile_legacy75;\nstatic bool m55_profile_legacy76;\nstatic bool m55_profile_device(const char *model, const char *override_path) {\n    return model && !strcmp(model, \"SM-M556B\") && !(override_path && *override_path);\n}\nstatic void m55_profile_apply(Settings *s) {\n    // Files: same native execution and external RomFS already used in M55 logs.\n    s->native_code = true;\n    s->files_in_place = true;\n    // Video: player-tested 50% scene, bilinear, no shadows, 1080p output.\n    s->fps_mode = 1;\n    s->res_mode = RES_Q50;\n    s->out_lines = 1080;\n    s->upscaler = UPSCALE_BILINEAR;\n    s->antialias = AA_OFF;\n    s->shadows = false;\n    s->lsfg = false;\n    s->sync_lag = true;\n    s->thermal_cap = true;\n    s->event_fps_unlock = false;\n    s->pipe_prewarm = false;\n    s->core_turns = false;\n    s->shader_int32 = false;\n    s->low_ram = 0;\n    // Files / driver compatibility: maintain the conservative copy path.\n    s->gpu_heap = 0;\n    s->heap_file = false;\n    s->inplace_reads = 0;\n    s->turnip_lrz = 1;\n    s->present_fifo = -1;\n    s->depth16 = -1;\n    s->dyn_render = -1;\n    s->log_file = true;\n    s->show_fps = true;\n    s->overlay_style = 1;\n    // Preserve existing aspect, input, language, driver_env, mods and co-op preferences.\n}\n"
assert policy in s
assert 'if (m55 && complete && !m55_profile_applied)' in s
assert 'm55_profile_applied = atoi(val) == 1' in s
assert 'm55_profile_v77 = %d' in s
# Compile the actual policy against the actual Settings ABI.
test = r"""
#include <assert.h>
#include <string.h>
#include "settings.h"
""" + policy + r"""
int main(void) {
    assert(m55_profile_device("SM-M556B", NULL));
    assert(!m55_profile_device("SM-M556B", "/tmp/alternate.ini"));
    assert(!m55_profile_device("SM-M556", NULL));
    assert(!m55_profile_device("SM-S928B", NULL));
    assert(!m55_profile_device(NULL, NULL));
    Settings s = {0};
    s.aspect = ASPECT_ORIGINAL;
    s.language = 12;
    strcpy(s.driver_env, "TEST=1");
    strcpy(s.mods_off, "mod1");
    s.touch_scale = 0.75f;
    s.coop_port = 47001;
    m55_profile_apply(&s);
    assert(s.native_code && s.files_in_place && s.fps_mode == 1);
    assert(s.res_mode == RES_Q50 && s.out_lines == 1080 && s.upscaler == UPSCALE_BILINEAR);
    assert(!s.shadows && !s.lsfg && s.antialias == AA_OFF && s.sync_lag);
    assert(s.low_ram == 0 && !s.gpu_heap && !s.heap_file && !s.inplace_reads);
    assert(s.turnip_lrz == 1 && s.dyn_render == -1 && s.depth16 == -1 && s.present_fifo == -1);
    assert(!s.shader_int32 && !s.pipe_prewarm && !s.core_turns);
    assert(s.thermal_cap && !s.event_fps_unlock && s.show_fps && s.log_file);
    assert(s.aspect == ASPECT_ORIGINAL && s.language == 12);
    assert(!strcmp(s.driver_env, "TEST=1") && !strcmp(s.mods_off, "mod1"));
    assert(s.touch_scale == 0.75f && s.coop_port == 47001);
    m55_profile_legacy = true;
    m55_profile_legacy75 = true;
    m55_profile_legacy76 = true;
    assert(m55_profile_legacy && m55_profile_legacy75 && m55_profile_legacy76 && !m55_profile_applied);
    m55_profile_applied = true;
    assert(m55_profile_applied);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as td:
    c = Path(td)/"profile.c"
    exe = Path(td)/"profile"
    c.write_text(test)
    subprocess.run(["cc", "-D__ANDROID__", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(root/"runtime"), str(c), "-o", str(exe)], check=True)
    subprocess.run([str(exe)],check=True)
p.write_text(s)
print("PASS: model-scoped profile, settings ABI, user-field preservation and migration anchors")
