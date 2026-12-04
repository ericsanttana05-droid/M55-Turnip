#!/usr/bin/env python3
"""Exercise production wait paths against Vulkan and wait-state stubs on the host."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

source = Path(sys.argv[1])
headers = Path(sys.argv[2])
vk_dir = source / "runtime/nvn/vulkan"
text = (vk_dir / "exec.c").read_text()
device_text = (vk_dir / "device.c").read_text()
policy_signature = "static bool m55_v55_no_sync2(bool native_profile, const char *override)"
policy_start = device_text.index(policy_signature + " {")
policy = device_text[policy_start:device_text.index("\n}", policy_start) + 2]

def function(signature):
    start = text.index(signature + " {")
    return text[start:text.index("\n}", start) + 2]

prefix = r'''
#define VK_NO_PROTOTYPES
#include "device_compat.h"
#include <assert.h>
#include <setjmp.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SEQ_FENCES 64
#define __ANDROID__ 1
#define WD_GPU_WAIT 0
#define VK_TIMING_TIMELINE 0
#define BP_GPU_WAIT_NS 0
typedef int WdMark;
static struct { VkDevice dev; VkSemaphore timeline; } g_vk;
static _Atomic uint64_t done_cached, seq_wait_failed;
static _Atomic int seq_wait_error;
static _Atomic bool seq_fences_on;
static bool waiter;
static VkFence seq_fence[SEQ_FENCES];
static VkResult host_wait, timeline_wait, reset_result, terminal;
static uint64_t terminal_seq, resolved, retired, slot_wait;
static unsigned timeline_calls, reset_calls;
static const char *operation, *wait_why;
static uint64_t stat_wait_ns, cum_wait;
static jmp_buf stopped;
static uint64_t SDL_GetTicksNS(void) { static uint64_t count; return ++count; }
static bool seq_thread_on(void) { return waiter; }
static const char *seq_driver_wait(void) { return seq_fences_on ? "vkWaitForFences" : "vkWaitSemaphores"; }
static VkResult seq_wait_done(uint64_t seq) { slot_wait = seq; return host_wait; }
static void cq_resolve_done(uint64_t seq) { resolved = seq; }
static void gcopy_retire(uint64_t seq) { retired = seq; }
static void done_note(uint64_t seq) { if (seq > done_cached) done_cached = seq; }
static void vk_require_running(void) {}
static bool bench_on(void) { return false; }
static bool vk_timing_trace_on(void) { return false; }
static void bench_record(int key, uint64_t ns) { (void)key; (void)ns; }
static void vk_timing_trace_wait(int key, uint64_t ns) { (void)key; (void)ns; }
static WdMark vk_wd_enter(int reason, uint64_t seq) { (void)reason; (void)seq; return 0; }
static void vk_wd_leave(WdMark mark) { (void)mark; }
static void wait_account(uint64_t ns) { (void)ns; }
static VkResult vkWaitSemaphores(VkDevice dev, const VkSemaphoreWaitInfo *info, uint64_t ns) {
    (void)dev; assert(info->semaphoreCount == 1 && ns == 10000000000ull);
    timeline_calls++;
    return timeline_wait;
}
static VkResult vkResetFences(VkDevice dev, uint32_t count, const VkFence *fence) {
    (void)dev; assert(count == 1 && *fence == seq_fence[1]);
    reset_calls++;
    return reset_result;
}
static _Noreturn void vk_stop_gpu(const char *op, VkResult result, uint64_t seq, uint64_t ns) {
    (void)ns;
    operation = op;
    terminal = result;
    terminal_seq = seq;
    longjmp(stopped, 1);
}
'''

main = r'''
int main(void) {
    assert(m55_v55_no_sync2(true, NULL));
    assert(!m55_v55_no_sync2(false, NULL));
    assert(!m55_v55_no_sync2(true, "0"));
    assert(m55_v55_no_sync2(false, "1"));
    const uint32_t legacy = VK_MAKE_API_VERSION(0, 1, 1, 128);
    assert(vk_m55_native_supported(0x5143, VK_DRIVER_ID_QUALCOMM_PROPRIETARY, legacy, "Adreno (TM) 644"));
    assert(!vk_m55_native_supported(0x5143, VK_DRIVER_ID_MESA_TURNIP, legacy, "Adreno (TM) 644"));
    assert(!vk_m55_native_supported(0x5143, VK_DRIVER_ID_QUALCOMM_PROPRIETARY, VK_API_VERSION_1_2, "Adreno 644"));
    assert(!vk_m55_native_supported(0x5143, VK_DRIVER_ID_QUALCOMM_PROPRIETARY, legacy, "Adreno 6440"));

    timeline_wait = VK_TIMEOUT;
    done_cached = 7;
    if (!setjmp(stopped)) { vk_wait_seq(7); assert(0); }
    assert(timeline_calls == 1 && terminal == VK_TIMEOUT && terminal_seq == 7);
    assert(strcmp(vk_result_name(terminal), "VK_TIMEOUT") == 0 && !resolved && !retired);

    timeline_wait = VK_SUCCESS;
    vk_wait_seq(7);
    assert(resolved == 7 && retired == 7 && timeline_calls == 2);

    waiter = seq_fences_on = true;
    host_wait = VK_SUCCESS;
    vk_wait_seq(8);
    assert(slot_wait == 8 && resolved == 8 && retired == 8 && timeline_calls == 2);

    host_wait = VK_TIMEOUT;
    if (!setjmp(stopped)) { vk_wait_seq(9); assert(0); }
    assert(terminal == VK_TIMEOUT && terminal_seq == 9);
    assert(strcmp(operation, "GPU completion waiter (host wait)") == 0 && retired == 8);


    seq_wait_error = VK_ERROR_OUT_OF_HOST_MEMORY;
    seq_wait_failed = 9;
    if (!setjmp(stopped)) { vk_wait_seq(10); assert(0); }
    assert(terminal == VK_ERROR_OUT_OF_HOST_MEMORY && terminal_seq == 9);
    assert(strcmp(operation, "vkWaitForFences") == 0 && retired == 8);

    seq_wait_error = VK_SUCCESS;
    host_wait = VK_TIMEOUT;
    seq_fence[1] = (VkFence)(uintptr_t)1;
    if (!setjmp(stopped)) { (void)seq_fence_for(65); assert(0); }
    assert(terminal == VK_TIMEOUT && terminal_seq == 1 && !reset_calls);
    host_wait = VK_SUCCESS;
    reset_result = VK_ERROR_DEVICE_LOST;
    if (!setjmp(stopped)) { (void)seq_fence_for(65); assert(0); }
    assert(terminal == VK_ERROR_DEVICE_LOST && terminal_seq == 65 && reset_calls == 1);
    assert(strcmp(operation, "vkResetFences") == 0);
    reset_result = VK_SUCCESS;
    assert(seq_fence_for(65) == seq_fence[1] && slot_wait == 1 && reset_calls == 2);
    puts("PASS: Qualcomm/Turnip policy, timeout vs. loss, completion gate and fence reuse");
}
'''

with tempfile.TemporaryDirectory() as directory:
    build = Path(directory)
    tested = [
        "static void seq_check_waiter(void)",
        "static VkFence seq_fence_for(uint64_t seq)",
        "void vk_wait_seq(uint64_t seq)",
        "const char *vk_result_name(VkResult result)",
    ]
    c_file = build / "test.c"
    c_file.write_text("\n".join([prefix, policy, *(function(sig) for sig in tested), main]))
    test = build / "test"
    subprocess.run([os.environ.get("CC", "cc"), "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                    "-I", str(headers), "-I", str(vk_dir), str(c_file), "-o", str(test)], check=True)
    subprocess.run([str(test)], check=True)
