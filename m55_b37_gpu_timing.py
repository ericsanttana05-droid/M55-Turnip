#!/usr/bin/env python3
"""B37: sampled GPU timestamp telemetry using existing Mesa RP timestamp path."""
import difflib,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
root=Path(sys.argv[1])
recipe=Path(sys.argv[3])
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
r=subprocess.run([sys.executable,"-B",os.environ["M55_B36_ORIGINAL"],*sys.argv[1:]],check=True,stdout=subprocess.PIPE,text=True)
identity=r.stdout.strip()
assert identity==expected
p=root/"src/freedreno/vulkan/tu_autotune.cc"
old=p.read_text()
base=json.loads((recipe.parent/"m55-b36-audit.json").read_text())
assert hashlib.sha256(old.encode()).hexdigest()==base["after_sha256"]
assert base["base_cache_build_id"]==identity
s=old
changes=[]
def replace(a,b):
    global s
    assert s.count(a)==1,"B37 exact source anchor mismatch: "+a
    s=s.replace(a,b,1)
    changes.append((a,b))
replace("   TS_TILE = BIT(3), /* Enable tracking per-tile timestamp metric. */",
"""   TS_TILE = BIT(3), /* Enable tracking per-tile timestamp metric. */
   M55_SAMPLE_TS = BIT(4), /* Local sampled timestamp; never in active_config. */""")
replace("""   constexpr bool set_algo(algorithm a)
   {""",
"""   constexpr void m55_enable_sample_timestamp()
   {
      metric_flags |= static_cast<uint8_t>(metric_flag::TS) |
                      static_cast<uint8_t>(metric_flag::M55_SAMPLE_TS);
   }

   constexpr bool set_algo(algorithm a)
   {""")
replace("""   *rp_ctx = cb_ctx.attach_rp_entry(device, std::move(history_handle), config, rp_state->drawcall_count);""",
"""   // Record a small subset of eligible BANDWIDTH passes using the
   // existing timestamp packets, without changing the active algorithm.
   // Do not touch explicit forced choices or existing timestamp modes.
   if (device->physical_device->dev_id.chip_id == 0x6060201ull &&
       config.is_enabled(algorithm::BANDWIDTH) &&
       !config.test(metric_flag::TS) && !early_return_mode) {
      static thread_local uint32_t m55_rng = 0x9e3779b9u;
      m55_rng ^= m55_rng << 13;
      m55_rng ^= m55_rng >> 17;
      m55_rng ^= m55_rng << 5;
      if ((m55_rng & 31u) == 0)
         config.m55_enable_sample_timestamp();
   }
   *rp_ctx = cb_ctx.attach_rp_entry(device, std::move(history_handle), config, rp_state->drawcall_count);""")
# Keep sampled timestamps out of the upstream adaptive averages; SAMPLES is
# still processed exactly as before. Read only after the existing fence.
replace("""      if (entry_config.test(metric_flag::TS)) {
         if (entry.sysmem) {""",
"""      if (entry_config.test(metric_flag::M55_SAMPLE_TS)) {
         const auto &gpu = entry.get_gpu_data();
         // Missing or reversed timestamps are rejected, never interpreted as
         // a huge unsigned duration. Binning is optional on GMEM.
         constexpr uint64_t max_ticks = 192000000ull; // 10 s sanity bound
         bool valid = gpu.ts_start != 0 && gpu.ts_end >= gpu.ts_start;
         uint64_t rp_ticks = valid ? gpu.ts_end - gpu.ts_start : 0;
         uint64_t bin_ticks = 0;
         if (gpu.ts_binning_start || gpu.ts_binning_end) {
            bool bin_valid = !entry.sysmem && gpu.ts_binning_start != 0 &&
                             gpu.ts_binning_end >= gpu.ts_binning_start;
            valid = valid && bin_valid;
            if (bin_valid)
               bin_ticks = gpu.ts_binning_end - gpu.ts_binning_start;
         }
         valid = valid && rp_ticks <= max_ticks && bin_ticks <= max_ticks &&
                 rp_ticks + bin_ticks > 0 && rp_ticks + bin_ticks <= max_ticks;
         struct m55_bucket {
            uint64_t count = 0, ticks = 0, bin_ticks = 0, draws = 0;
            uint64_t max_ticks = 0, max_hash = 0;
         };
         static thread_local m55_bucket m55_mode[2];
         static thread_local unsigned m55_seen = 0, m55_invalid = 0;
         static thread_local bool m55_first = true;
         ++m55_seen;
         if (valid) {
            auto &b = m55_mode[entry.sysmem ? 0 : 1];
            uint64_t total = rp_ticks + bin_ticks;
            ++b.count;
            b.ticks += total;
            b.bin_ticks += bin_ticks;
            b.draws += entry.draw_count;
            if (total > b.max_ticks) {
               b.max_ticks = total;
               b.max_hash = hash;
            }
         } else {
            ++m55_invalid;
         }
         if (m55_seen == (m55_first ? 32u : 128u)) {
            mesa_logi("[M55 B37 GPU] samples=%u invalid=%u "
                      "sys_n=%" PRIu64 " sys_ticks=%" PRIu64 " sys_draws=%" PRIu64
                      " sys_max_ticks=%" PRIu64 " sys_max_hash=%016" PRIx64
                      " gmem_n=%" PRIu64 " gmem_ticks=%" PRIu64 " gmem_draws=%" PRIu64
                      " gmem_bin_ticks=%" PRIu64 " gmem_max_ticks=%" PRIu64
                      " gmem_max_hash=%016" PRIx64,
                      m55_seen, m55_invalid, m55_mode[0].count, m55_mode[0].ticks,
                      m55_mode[0].draws, m55_mode[0].max_ticks, m55_mode[0].max_hash,
                      m55_mode[1].count, m55_mode[1].ticks, m55_mode[1].draws,
                      m55_mode[1].bin_ticks, m55_mode[1].max_ticks, m55_mode[1].max_hash);
            m55_mode[0] = {};
            m55_mode[1] = {};
            m55_seen = m55_invalid = 0;
            m55_first = false;
         }
         return; // Never feed these observations into the profiled policy.
      }
      if (entry_config.test(metric_flag::TS)) {
         if (entry.sysmem) {""")
restored=s
for a,b in reversed(changes):
    assert restored.count(b)==1
    restored=restored.replace(b,a,1)
assert restored==old
test=r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
constexpr uint64_t cap=192000000ull;
static bool valid(uint64_t a,uint64_t b,uint64_t c,uint64_t d,bool sys) {
    bool ok=a!=0 && b>=a;
    uint64_t rp=ok?b-a:0,bin=0;
    if(c||d){
        bool v=!sys && c!=0 && d>=c;
        ok=ok&&v;
        if(v)bin=d-c;
    }
    return ok&&rp<=cap&&bin<=cap&&rp+bin>0&&rp+bin<=cap;
}
int main(){
    assert(valid(1,101,0,0,true));
    assert(valid(100,200,10,90,false));
    assert(valid(100,200,0,0,false));
    assert(!valid(0,100,0,0,true));
    assert(!valid(100,99,0,0,true));
    assert(!valid(100,100,0,0,true));
    assert(!valid(1,100,1,10,true));
    assert(!valid(1,100,0,10,false));
    assert(!valid(1,100,100,10,false));
    assert(!valid(1,UINT64_MAX,0,0,false));
    assert(!valid(1,cap+1,1,2,false));
    uint32_t rng=0x9e3779b9u;
    unsigned selected=0;
    for(unsigned i=0;i<1000000;++i){
        rng^=rng<<13; rng^=rng>>17; rng^=rng<<5;
        selected+=(rng&31u)==0;
    }
    assert(selected>30000 && selected<32500);
    printf("PASS: B37 timestamp validity and bounded sampling model; selected=%u/1000000\n",selected);
}
'''
with tempfile.TemporaryDirectory() as d:
    src=Path(d)/"test.cc";exe=Path(d)/"test"
    src.write_text(test)
    subprocess.run(["g++","-std=c++17","-O2",str(src),"-o",str(exe)],check=True,stdout=sys.stderr)
    subprocess.run([str(exe)],check=True,stdout=sys.stderr)
p.write_text(s)
patch="".join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),fromfile="a/src/freedreno/vulkan/tu_autotune.cc",tofile="b/src/freedreno/vulkan/tu_autotune.cc"))
assert patch
(recipe.parent/"m55-b37-timing.patch").write_text(patch)
(recipe.parent/"m55-b37-timing-test.cc").write_text(test)
(recipe.parent/"m55-b37-audit.json").write_text(json.dumps({
    "base_cache_build_id":identity,"audited_source":"src/freedreno/vulkan/tu_autotune.cc",
    "before_sha256":hashlib.sha256(old.encode()).hexdigest(),
    "after_sha256":hashlib.sha256(s.encode()).hexdigest(),
    "patch_sha256":hashlib.sha256(patch.encode()).hexdigest(),
    "scope":"FD644 local timestamp sampling via upstream RP metric; no render decision or cache format change",
    "host_test":"passed"
},indent=2)+"\n")
print("PASS: B37 exact B36 lineage and timestamp observation patch",file=sys.stderr)
print(identity)
