#!/usr/bin/env python3
"""B38: narrow, reversible, per-history measured-mode experiment."""
import difflib,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
root=Path(sys.argv[1])
recipe=Path(sys.argv[3])
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
r=subprocess.run([sys.executable,"-B",os.environ["M55_B37_ORIGINAL"],*sys.argv[1:]],check=True,stdout=subprocess.PIPE,text=True)
identity=r.stdout.strip()
assert identity==expected
p=root/"src/freedreno/vulkan/tu_autotune.cc"
old=p.read_text()
base=json.loads((recipe.parent/"m55-b37-audit.json").read_text())
assert hashlib.sha256(old.encode()).hexdigest()==base["after_sha256"]
assert base["base_cache_build_id"]==identity
s=old
changes=[]
def replace(a,b):
    global s
    assert s.count(a)==1,"B38 exact source anchor mismatch: "+a
    s=s.replace(a,b,1)
    changes.append((a,b))
# One exact implementation shared by the device source and standalone host test.
policy=r'''
struct m55_b38_policy {
   static constexpr uint64_t window_ns = 15'000'000'000ull;
   static constexpr uint64_t freshness_ns = 10'000'000'000ull;
   static constexpr uint64_t cap_ticks = 192000000ull;
   using signature_t = std::array<uint64_t, 10>;
   struct bucket {
      std::array<uint64_t, 8> ticks{}, samples{};
      unsigned n = 0, pos = 0;
      uint64_t last = 0;
      void add(uint64_t t, uint64_t z, uint64_t now) {
         ticks[pos] = t; samples[pos] = z;
         pos = (pos + 1) % ticks.size();
         if (n < ticks.size()) ++n;
         last = now;
      }
      uint64_t mean(const std::array<uint64_t, 8> &v) const {
         uint64_t sum = 0;
         for (unsigned i = 0; i < n; ++i) sum += v[i];
         return n ? sum / n : 0;
      }
   };
   struct decision { bool gmem, sample, probe, learned; uint64_t generation; };
   signature_t sig{};
   bucket sys, gm;
   uint64_t generation = 0, start = 0, seq = 0;
   bool blocked = false;
   void reset(const signature_t &s, uint64_t now) {
      sig = s; sys = {}; gm = {}; start = now;
      seq = 0; blocked = false; ++generation;
   }
   bool comparable(uint64_t now) const {
      if (sys.n < 5 || gm.n < 5 || now < sys.last || now < gm.last ||
          now - sys.last > freshness_ns || now - gm.last > freshness_ns)
         return false;
      uint64_t a = sys.mean(sys.samples), b = gm.mean(gm.samples);
      if (!a || !b) return false;
      uint64_t lo = a < b ? a : b, hi = a < b ? b : a;
      return hi - lo <= lo / 4; // observed sample proxy within 25%
   }
   bool prefer_gmem(uint64_t now) const {
      if (blocked || !comparable(now)) return false;
      uint64_t a = sys.mean(sys.ticks), b = gm.mean(gm.ticks);
      return a >= 19200 && b * 5 <= a * 4; // >=1 ms baseline, >=20% saving
   }
   decision choose(const signature_t &s, uint64_t now) {
      if (!generation || sig != s || now < start || now - start >= window_ns)
         reset(s, now);
      ++seq;
      if (prefer_gmem(now)) {
         // Periodic baseline recheck; learned GMEM otherwise.
         if (seq % 8 == 0) return {false,true,false,true,generation};
         return {true,seq % 8 == 1,false,true,generation};
      }
      // Never explore before baseline observations; at most 1/32 eligible calls.
      if (!blocked && sys.n >= 3 && sys.mean(sys.ticks) >= 19200 &&
          now >= sys.last && now - sys.last <= freshness_ns && seq % 32 == 0)
         return {true,true,true,false,generation};
      return {false,seq % 8 == 0,false,false,generation};
   }
   bool observe(uint64_t gen, bool gmem, uint64_t ticks, uint64_t samples, uint64_t now) {
      if (!gen || gen != generation || now < start || now - start >= window_ns ||
          !ticks || ticks > cap_ticks || !samples || samples > UINT32_MAX)
         return false;
      if (gmem && sys.n >= 3) {
         uint64_t a = sys.mean(sys.ticks);
         // Abort experiments in this window if an alternate is very expensive.
         if (ticks >= 384000 || ticks >= a * 2) blocked = true;
      }
      (gmem ? gm : sys).add(ticks,samples,now);
      return true;
   }
};
'''
replace("struct tu_autotune::rp_history {\n",policy+"\nstruct tu_autotune::rp_history {\n")
replace("   uint32_t draw_count;\n\n   rp_entry(", """   uint32_t draw_count;
   uint64_t m55_b38_generation = 0;
   bool m55_b38_observed = false;

   rp_entry(""")
replace("   /** Bandwidth Estimation Algorithm **/\n", """   // Only allocated for the observed candidate hash, per history and device.
   std::mutex m55_b38_mutex;
   std::unique_ptr<m55_b38_policy> m55_b38;

   /** Bandwidth Estimation Algorithm **/
""")
# Select before the existing attach, so the entry's timestamp flag matches
# its choice. Original forced paths, explicit algorithms and preempt modes
# remain untouched. Only the identified SYSMEM candidate is eligible.
replace("""   // Record a small subset of eligible BANDWIDTH passes using the
   // existing timestamp packets, without changing the active algorithm.""",
"""   std::optional<render_mode> m55_b38_mode;
   uint64_t m55_b38_generation = 0;
   if (device->physical_device->dev_id.chip_id == 0x6060201ull &&
       key.hash == 0x4de459e4c5073cd8ull &&
       config.is_enabled(algorithm::BANDWIDTH) &&
       !config.test(metric_flag::TS) &&
       !config.test(mod_flag::PREEMPT_OPTIMIZE) && !early_return_mode &&
       !cmd_state->per_layer_render_area && rp_state->drawcall_count >= 5) {
      const auto baseline = history.bandwidth.get_optimal_mode(history, cmd_state, pass, framebuffer, rp_state, 12, true);
      m55_b38_mode = baseline;
      if (baseline == render_mode::SYSMEM) {
         const auto &area = cmd_state->render_areas[0];
         const m55_b38_policy::signature_t sig = {
            rp_state->drawcall_count, rp_state->drawcall_bandwidth_per_sample_sum,
            area.extent.width, area.extent.height,
            static_cast<uint32_t>(area.offset.x), static_cast<uint32_t>(area.offset.y),
            framebuffer->layers, pass->num_views,
            pass->sysmem_bandwidth_per_pixel, pass->gmem_bandwidth_per_pixel
         };
         std::scoped_lock lock(history.m55_b38_mutex);
         if (!history.m55_b38)
            history.m55_b38 = std::make_unique<m55_b38_policy>();
         const auto d = history.m55_b38->choose(sig, os_time_get_nano());
         m55_b38_mode = d.gmem ? render_mode::GMEM : render_mode::SYSMEM;
         if (d.sample) {
            config.m55_enable_sample_timestamp();
            m55_b38_generation = d.generation;
            if (d.probe || d.learned)
               mesa_logi("[M55 B38 PICK] hash=%016" PRIx64 " generation=%" PRIu64
                         " gmem=%u probe=%u learned=%u draws=%u",
                         key.hash,d.generation,unsigned(d.gmem),unsigned(d.probe),
                         unsigned(d.learned),rp_state->drawcall_count);
         }
      } else {
         // If the base decision changes, discard old SYSMEM comparison state.
         std::scoped_lock lock(history.m55_b38_mutex);
         if (history.m55_b38)
            history.m55_b38->reset({},os_time_get_nano());
      }
   }
   // Record a small subset of eligible BANDWIDTH passes using the
   // existing timestamp packets, without changing the active algorithm.""")
replace("   *rp_ctx = cb_ctx.attach_rp_entry(device, std::move(history_handle), config, rp_state->drawcall_count);",
"""   *rp_ctx = cb_ctx.attach_rp_entry(device, std::move(history_handle), config, rp_state->drawcall_count);
   (*rp_ctx)->m55_b38_generation = m55_b38_generation;""")
replace("""   if (config.is_enabled(algorithm::BANDWIDTH)) {
      const bool m55 = device->physical_device->dev_id.chip_id == 0x6060201ull;
      const uint64_t factor = m55 ? 12 : 11;
      return history.bandwidth.get_optimal_mode(history, cmd_state, pass, framebuffer, rp_state, factor, m55);
   }""",
"""   if (m55_b38_mode)
      return *m55_b38_mode;
   if (config.is_enabled(algorithm::BANDWIDTH)) {
      const bool m55 = device->physical_device->dev_id.chip_id == 0x6060201ull;
      const uint64_t factor = m55 ? 12 : 11;
      return history.bandwidth.get_optimal_mode(history, cmd_state, pass, framebuffer, rp_state, factor, m55);
   }""")
# B37 already validates timestamps and updates SAMPLES before this branch.
# Read fence-completed sample once per entry; delayed generations discarded.
replace("""         struct m55_bucket {
""",
"""         if (entry.m55_b38_generation && !entry.m55_b38_observed) {
            entry.m55_b38_observed = true;
            if (valid && entry_config.test(metric_flag::SAMPLES)) {
               std::scoped_lock lock(m55_b38_mutex);
               const uint64_t now = os_time_get_nano();
               if (m55_b38 && m55_b38->observe(entry.m55_b38_generation, !entry.sysmem,
                       rp_ticks + bin_ticks, entry.get_samples_passed(), now)) {
                  const auto &p = *m55_b38;
                  mesa_logi("[M55 B38 OBS] hash=%016" PRIx64 " generation=%" PRIu64
                            " actual_gmem=%u ticks=%" PRIu64 " sys_n=%u gmem_n=%u"
                            " sys_mean=%" PRIu64 " gmem_mean=%" PRIu64
                            " sys_z=%" PRIu64 " gmem_z=%" PRIu64
                            " comparable=%u prefer_gmem=%u blocked=%u",
                            hash,p.generation,unsigned(!entry.sysmem),rp_ticks+bin_ticks,
                            p.sys.n,p.gm.n,p.sys.mean(p.sys.ticks),p.gm.mean(p.gm.ticks),
                            p.sys.mean(p.sys.samples),p.gm.mean(p.gm.samples),
                            unsigned(p.comparable(now)),unsigned(p.prefer_gmem(now)),unsigned(p.blocked));
               }
            }
         }
         struct m55_bucket {
""")
restored=s
for a,b in reversed(changes):
    assert restored.count(b)==1
    restored=restored.replace(b,a,1)
assert restored==old
test=r'''
#include <array>
#include <cstdint>
#include <cassert>
#include <cstdio>
'''+policy+r'''
int main(){
   m55_b38_policy p;
   m55_b38_policy::signature_t sig{};
   sig[0]=120;
   uint64_t now=1000000, probes=0, learned=0;
   for(unsigned i=0;i<500;++i){
      auto d=p.choose(sig,now);
      if(d.probe){assert((i+1)%32==0 && d.gmem && d.sample); ++probes;}
      if(d.learned && d.gmem) ++learned;
      if(d.sample) assert(p.observe(d.generation,d.gmem,d.gmem?60000:100000,100000,now));
      now+=1000000;
   }
   assert(probes>=5 && probes<=15 && learned>0 && p.prefer_gmem(now));
   auto oldgen=p.generation;
   sig[0]++;
   auto d=p.choose(sig,now);
   assert(!d.gmem && !d.learned && p.generation!=oldgen);
   assert(!p.observe(oldgen,true,60000,100000,now));
   for(int i=0;i<5;i++){
      assert(p.observe(p.generation,false,100000,100000,now));
      assert(p.observe(p.generation,true,60000,200000,now));
   }
   assert(!p.comparable(now)&&!p.prefer_gmem(now));
   p.reset(sig,now);
   for(int i=0;i<5;i++)assert(p.observe(p.generation,false,100000,100000,now));
   assert(p.observe(p.generation,true,220000,100000,now));
   assert(p.blocked&&!p.prefer_gmem(now));
   for(int i=0;i<128;i++)assert(!p.choose(sig,now).gmem);
   auto gen=p.generation;
   now+=m55_b38_policy::window_ns;
   d=p.choose(sig,now);
   assert(d.generation!=gen&&!p.blocked&&!d.gmem);
   assert(!p.observe(d.generation,false,0,1,now));
   assert(!p.observe(d.generation,false,100,0,now));
   for(int i=0;i<5;i++){
      p.observe(d.generation,false,100000,100000,now);
      p.observe(d.generation,true,85000,100000,now);
   }
   assert(!p.prefer_gmem(now)); // margin too small
   p.reset(sig,now);
   for(int i=0;i<5;i++){
      p.observe(p.generation,false,100000,100000,now);
      p.observe(p.generation,true,60000,100000,now);
   }
   assert(p.prefer_gmem(now));
   assert(!p.prefer_gmem(now+m55_b38_policy::freshness_ns+1));
   printf("PASS: B38 shared policy implementation; probes=%llu learned=%llu; signature reset, stale/invalid samples, sample comparability, margin and slow-mode abort\n",(unsigned long long)probes,(unsigned long long)learned);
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
(recipe.parent/"m55-b38-adaptive.patch").write_text(patch)
(recipe.parent/"m55-b38-adaptive-test.cc").write_text(test)
(recipe.parent/"m55-b38-audit.json").write_text(json.dumps({
    "base_cache_build_id":identity,"audited_source":"src/freedreno/vulkan/tu_autotune.cc",
    "before_sha256":hashlib.sha256(old.encode()).hexdigest(),
    "after_sha256":hashlib.sha256(s.encode()).hexdigest(),
    "patch_sha256":hashlib.sha256(patch.encode()).hexdigest(),
    "scope":"FD644 one observed RP hash, runtime mode selection only; existing shader/cache format untouched",
    "host_test":"passed"
},indent=2)+"\n")
print("PASS: B38 exact B37 lineage and bounded measured-mode policy",file=sys.stderr)
print(identity)
