#!/usr/bin/env python3
"""B30: bounded exact-key single-flight on compute shader cache misses."""
import difflib
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
rel = "src/freedreno/vulkan/tu_pipeline.cc"
p = root / rel
old = p.read_text()
s = old
headers = r"""
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <mutex>
"""
helper = r"""
// The registry holds only identities of active calls, never shader objects.
// No cache operation or driver callback takes place under its mutex.
namespace {
constexpr unsigned m55_flight_capacity = 64;
struct M55FlightSlot {
   const void *device = nullptr, *cache = nullptr;
   unsigned char key[BLAKE3_KEY_LEN] = {};
};
static M55FlightSlot m55_flights[m55_flight_capacity];
static std::mutex m55_flight_mutex;
static std::condition_variable m55_flight_cv;
static thread_local bool m55_flight_owned = false;
enum class M55FlightResult { owner, bypass, timeout };

class M55ComputeFlight {
   int slot = -1;
public:
   bool waited = false;
   M55ComputeFlight() = default;
   M55ComputeFlight(const M55ComputeFlight &) = delete;
   M55ComputeFlight &operator=(const M55ComputeFlight &) = delete;
   ~M55ComputeFlight() { release(); }

   M55FlightResult acquire(const void *device, const void *cache,
                           const unsigned char *key,
                           std::chrono::milliseconds timeout = std::chrono::seconds(15)) {
      if (!device || !cache || slot >= 0 || m55_flight_owned)
         return M55FlightResult::bypass;
      const auto deadline = std::chrono::steady_clock::now() + timeout;
      std::unique_lock<std::mutex> lock(m55_flight_mutex);
      for (;;) {
         int free_slot = -1;
         bool match = false;
         for (unsigned i = 0; i < m55_flight_capacity; ++i) {
            auto &e = m55_flights[i];
            if (!e.device) {
               if (free_slot < 0) free_slot = (int)i;
            } else if (e.device == device && e.cache == cache &&
                       std::memcmp(e.key, key, sizeof(e.key)) == 0) {
               match = true;
               break;
            }
         }
         if (!match) {
            if (free_slot < 0)
               return M55FlightResult::bypass;
            auto &e = m55_flights[free_slot];
            e.device = device;
            e.cache = cache;
            std::memcpy(e.key, key, sizeof(e.key));
            slot = free_slot;
            m55_flight_owned = true;
            return M55FlightResult::owner;
         }
         waited = true;
         if (m55_flight_cv.wait_until(lock, deadline) == std::cv_status::timeout)
            return M55FlightResult::timeout;
      }
   }

   void release() {
      if (slot < 0) return;
      {
         std::lock_guard<std::mutex> lock(m55_flight_mutex);
         m55_flights[slot] = M55FlightSlot{};
         slot = -1;
         m55_flight_owned = false;
      }
      m55_flight_cv.notify_all();
   }
};
} // namespace
"""

test = r"""
#include <cassert>
#include <thread>
#include <atomic>
#define BLAKE3_KEY_LEN 32
""" + headers + helper + r"""
int main() {
   int device = 1, cache = 2, other_cache = 3, other_device = 4;
   unsigned char key[32] = {}, other[32] = {};
   other[31] = 1;
   M55ComputeFlight first;
   assert(first.acquire(&device,&cache,key)==M55FlightResult::owner);
   M55ComputeFlight nested;
   assert(nested.acquire(&device,&cache,other)==M55FlightResult::bypass);
   std::thread independent([&] {
      M55ComputeFlight f;
      assert(f.acquire(&device,&cache,other)==M55FlightResult::owner);
      f.release();
      assert(f.acquire(&device,&other_cache,key)==M55FlightResult::owner);
      f.release();
      assert(f.acquire(&other_device,&cache,key)==M55FlightResult::owner);
   });
   independent.join();
   std::thread timed([&] {
      M55ComputeFlight f;
      assert(f.acquire(&device,&cache,key,std::chrono::milliseconds(10))==M55FlightResult::timeout);
      assert(f.waited);
   });
   timed.join();
   std::atomic<bool> entering{false};
   std::thread follower([&] {
      M55ComputeFlight f;
      entering.store(true);
      assert(f.acquire(&device,&cache,key)==M55FlightResult::owner);
   });
   while (!entering.load()) std::this_thread::yield();
   first.release();
   follower.join();
   // RAII release is identical on failure and success; no stale ownership.
   { M55ComputeFlight f; assert(f.acquire(&device,&cache,key)==M55FlightResult::owner); }
   { M55ComputeFlight f; assert(f.acquire(&device,&cache,key)==M55FlightResult::owner); }
   // Full registry must bypass a different identity without waiting.
   for (auto &e : m55_flights) { e.device=&device; e.cache=&other_cache; }
   { M55ComputeFlight f; assert(f.acquire(&device,&cache,key)==M55FlightResult::bypass); }
   for (auto &e : m55_flights) e=M55FlightSlot{};
}
"""
with tempfile.TemporaryDirectory() as td:
    src = Path(td)/"flight.cc"
    exe = Path(td)/"flight"
    src.write_text(test)
    subprocess.run(["c++","-std=c++17","-pthread","-Wall","-Wextra","-Werror",str(src),"-o",str(exe)],check=True)
    subprocess.run([str(exe)],check=True,timeout=25)

def replace(x,y):
    global s
    if s.count(x)!=1:
        raise RuntimeError("Unexpected B30 anchor: "+x)
    s=s.replace(x,y,1)
replace('#include "tu_pipeline.h"\n','#include "tu_pipeline.h"\n'+headers+'\n#include "util/log.h"\n#include "util/os_time.h"\n')
anchor="template <chip CHIP>\nstatic VkResult\ntu_compute_pipeline_create(VkDevice device,"
replace(anchor,helper+"\n"+anchor)
a=s.index(anchor)
b=s.index("tu_CreateComputePipelines(VkDevice device,",a)
part=s[a:b]
def edit(x,y):
    global part
    if part.count(x)!=1:
        raise RuntimeError("Unexpected B30 compute anchor: "+x)
    part=part.replace(x,y,1)

edit("   char *nir_initial_disasm = NULL;\n\n   if (!shader) {",
     """   char *nir_initial_disasm = NULL;
   M55ComputeFlight m55_flight;

   // Only ordinary cache misses on FD644, and only caches that retain
   // strong references. Capture and FAIL_ON_COMPILE_REQUIRED keep the
   // original path, as do externally synchronized application caches.
   if (dev->physical_device->dev_id.chip_id == 0x6060201ull &&
       !shader && !executable_info && cache &&
       cache->object_cache && !cache->weak_ref &&
       !(cache->flags & VK_PIPELINE_CACHE_CREATE_EXTERNALLY_SYNCHRONIZED_BIT) &&
       !(flags & VK_PIPELINE_CREATE_2_FAIL_ON_PIPELINE_COMPILE_REQUIRED_BIT_KHR)) {
      const int64_t flight_start = os_time_get_nano();
      const auto status = m55_flight.acquire(dev, cache, pipeline_blake3);
      const int64_t wait_us = (os_time_get_nano() - flight_start) / 1000;
      bool recheck_hit = false;
      if (status == M55FlightResult::owner) {
         // Another creator may have published since the initial miss.
         // Use Mesa's normal lookup/refcount; do not transfer raw pointers.
         bool ignored_hit = false;
         shader = tu_pipeline_cache_lookup(cache, pipeline_blake3,
                                           sizeof(pipeline_blake3), &ignored_hit);
         recheck_hit = shader != NULL;
         if (shader)
            m55_flight.release();
      }
      // Do not mark the application-cache feedback bit for a waited miss.
      // Log full key only for reuse/contended paths (not all cold shaders).
      if (recheck_hit || m55_flight.waited || status == M55FlightResult::timeout) {
         char hex[2 * BLAKE3_KEY_LEN + 1];
         static const char digits[] = "0123456789abcdef";
         for (unsigned i = 0; i < BLAKE3_KEY_LEN; ++i) {
            hex[2*i] = digits[pipeline_blake3[i] >> 4];
            hex[2*i+1] = digits[pipeline_blake3[i] & 15];
         }
         hex[2 * BLAKE3_KEY_LEN] = 0;
         mesa_logi("[M55 B30 FLIGHT] key=%s waited=%u wait_us=%lld recheck_hit=%u timeout=%u",
                   hex, (unsigned)m55_flight.waited, (long long)wait_us,
                   (unsigned)recheck_hit, (unsigned)(status == M55FlightResult::timeout));
      }
   }

   if (!shader) {""")
edit("      shader = tu_pipeline_cache_insert(cache, shader);\n   }\n\n   pipeline_feedback.duration",
     """      shader = tu_pipeline_cache_insert(cache, shader);
   }
   // Publish before releasing the identity; failures release via RAII.
   // The expensive per-pipeline allocation and emission are outside the gate.
   m55_flight.release();

   pipeline_feedback.duration""")
edit("fail:\n   if (shader)", "fail:\n   m55_flight.release();\n   if (shader)")
s=s[:a]+part+s[b:]
delta="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),
                                  fromfile="a/"+rel,tofile="b/"+rel))
assert delta
(root/"m55-b30-flight.patch").write_text(delta)
p.write_text(s)
print("PASS: B30 host concurrency, full key, device/cache scope, timeout, reentry, capacity and RAII release tests; exact source anchors")
