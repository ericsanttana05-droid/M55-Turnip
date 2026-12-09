#!/usr/bin/env python3
"""B41: bounded probation, measured admission and protected histories."""
import difflib,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
root=Path(sys.argv[1]);recipe=Path(sys.argv[3])
profile=os.environ["M55_B41_PROFILE"]
assert profile in ("smart","control")
expected="790babee11fa5b6c695c10230805c0b78507a871da91e2ae9759b7fb3aac06a1"
r=subprocess.run([sys.executable,"-B",os.environ["M55_B40_ORIGINAL"],*sys.argv[1:]],check=True,stdout=subprocess.PIPE,text=True)
identity=r.stdout.strip()
assert identity==expected
p=root/"src/freedreno/vulkan/tu_autotune.cc"
h=root/"src/freedreno/vulkan/tu_autotune.h"
old=p.read_text(); header=h.read_text()
base=json.loads((recipe.parent/"m55-b40-audit.json").read_text())
assert hashlib.sha256(old.encode()).hexdigest()==base["after_sha256"]
assert hashlib.sha256(header.encode()).hexdigest()==base["header_sha256"]
assert base["base_cache_build_id"]==identity
s=old;changes=[]
def replace(a,b):
    global s
    assert s.count(a)==1,"B41 exact anchor mismatch: "+a[:140]
    s=s.replace(a,b,1);changes.append((a,b))
old_registry=r'''
struct m55_b40_registry {
   static constexpr uint64_t ttl = 20'000'000'000ull;
   using signature_t = m55_b38_policy::signature_t;
   struct load_state {
      m55_b38_policy policy;
      uint64_t last = 0, accepted = 0;
      bool negative = false;
   };
   struct slot {
      uint64_t hash=0, score=0, last=0, token=0;
      load_state loads[3]{};
   };
   slot slots[4]{};
   uint64_t serial=0, epoch=0, eligible=0, last_probe=0;
   unsigned n_active=0, n_probe=0, n_denied=0, n_learned=0;
   unsigned n_admitted=0, n_observed=0, n_reused=0;
   unsigned n_new_load=0, n_new_structure=0, n_expired=0, n_evicted=0, n_cold=0;
   unsigned n_negative=0, n_suppressed=0, n_stale=0, n_accepted=0;
   // Four subdivisions per power of two; values <8 remain exact.
   // 0 is a separate class. Integer shifts avoid floating-point overhead.
   static uint64_t band(uint64_t v) {
      const unsigned shift=v>=8?61u-static_cast<unsigned>(__builtin_clzll(v)):0u;
      return (uint64_t(shift)<<3)|(v>>shift);
   }
   static signature_t classify(signature_t s) {
      s[0]=band(s[0]);s[1]=band(s[1]);
      return s;
   }
   static bool same_structure(const signature_t &a,const signature_t &b) {
      for(unsigned i=2;i<a.size();++i) if(a[i]!=b[i])return false;
      return true;
   }
   bool live(const slot &s,uint64_t now) const {
      return s.token && now>=s.last && now-s.last<=ttl;
   }
   slot *find(uint64_t hash,uint64_t now) {
      for(auto &s:slots) if(live(s,now)&&s.hash==hash) return &s;
      return nullptr;
   }
   unsigned active(uint64_t now) const {
      unsigned n=0;
      for(const auto &s:slots) n+=live(s,now);
      return n;
   }
   bool discover(uint64_t hash,uint64_t ticks,uint64_t now) {
      if(!ticks || ticks>m55_b38_policy::cap_ticks) return false;
      ++n_observed;
      if(auto *s=find(hash,now)){
         s->score=(3*s->score+ticks)/4;s->last=now;return false;
      }
      if(ticks<19200)return false;
      slot *candidate=nullptr;
      for(auto &s:slots){
         if(!live(s,now)){candidate=&s;break;}
         if(!candidate||s.score<candidate->score)candidate=&s;
      }
      if(live(*candidate,now)&&ticks<=candidate->score+candidate->score/4)return false;
      *candidate={};
      candidate->hash=hash;candidate->score=ticks;candidate->last=now;candidate->token=++serial;
      ++n_admitted;return true;
   }
   load_state &select(slot &s,const signature_t &raw,uint64_t now) {
      auto sig=classify(raw);
      load_state *target=nullptr;
      bool structural=false;
      for(auto &b:s.loads){
         if(!b.policy.generation)continue;
         if(same_structure(sig,b.policy.sig))structural=true;
         if(b.policy.sig==sig){target=&b;break;}
      }
      if(target){
         auto &p=target->policy;
         if(now>=p.start && now-p.start<m55_b38_policy::window_ns){
            target->last=now;++n_reused;return *target;
         }
         ++n_expired;
      }else{
         if(structural)++n_new_load;
         else ++n_new_structure;
         for(auto &b:s.loads){
            if(!b.policy.generation){target=&b;break;}
            if(!target||b.last<target->last)target=&b;
         }
         if(target->policy.generation)++n_evicted;
         else ++n_cold;
      }
      *target={};
      target->policy.reset(sig,now);
      target->policy.generation=++epoch; // unique across all slots, until device destruction
      target->last=now;
      return *target;
   }
   bool permit_probe(){
      if(eligible-last_probe<32){++n_denied;return false;}
      last_probe=eligible;++n_probe;return true;
   }
   m55_b38_policy::decision choose(load_state &b,uint64_t now){
      auto &p=b.policy;
      if(b.negative){
         ++p.seq;++n_suppressed;
         return {false,p.seq%32==0,false,false,p.generation};
      }
      auto d=p.choose(p.sig,now);
      if(d.probe&&!permit_probe()){d.gmem=false;d.probe=false;}
      n_learned+=d.learned&&d.gmem;
      return d;
   }
   load_state *observe(uint64_t hash,uint64_t gen,bool gm,uint64_t ticks,
                       uint64_t samples,uint64_t now){
      auto *s=find(hash,now);
      if(s){
         for(auto &b:s->loads){
            if(b.policy.generation!=gen || !gen)continue;
            auto &p=b.policy;
            if(!p.observe(gen,gm,ticks,samples,now))break;
            ++b.accepted;++n_accepted;
            // Latch negative evidence for the remainder of this 15s class window.
            if(!b.negative&&p.comparable(now)&&
               p.gm.mean(p.gm.ticks)>=p.sys.mean(p.sys.ticks)){
               b.negative=true;++n_negative;
            }
            return &b;
         }
      }
      ++n_stale;return nullptr;
   }
   void clear_interval(){
      n_active=n_probe=n_denied=n_learned=n_admitted=n_observed=n_reused=0;
      n_new_load=n_new_structure=n_expired=n_evicted=n_cold=0;
      n_negative=n_suppressed=n_stale=n_accepted=0;
   }
};
'''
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
registry=r'''
struct m55_b41_registry {
   static constexpr uint64_t ttl = 20'000'000'000ull;
   using signature_t = m55_b38_policy::signature_t;
   struct load_state {
      m55_b38_policy policy;
      uint64_t last = 0, accepted = 0;
      bool negative = false;
   };
   static constexpr uint64_t trial_ttl=3'000'000'000ull;
   static constexpr unsigned min_calls=8;
   static constexpr unsigned trial_count=8;
   struct probation {
      signature_t sig{};
      uint64_t generation=0,last=0,issued=0,ticks=0;
      unsigned calls=0, n=0;
   };
   struct slot {
      uint64_t hash=0, score=0, last=0, token=0;
      load_state loads[3]{};
      probation trials[trial_count]{};
   };
   slot slots[4]{};
   uint64_t serial=0, epoch=0, eligible=0, last_probe=0;
   unsigned n_active=0, n_probe=0, n_denied=0, n_learned=0;
   unsigned n_admitted=0, n_observed=0, n_reused=0;
   unsigned n_new_load=0, n_new_structure=0, n_expired=0, n_evicted=0, n_cold=0;
   unsigned n_negative=0, n_suppressed=0, n_stale=0, n_accepted=0;
   unsigned n_trial=0,n_trial_samples=0,n_cheap=0,n_protected=0,n_promoted=0,n_trial_drop=0,n_control=0;
   // Four subdivisions per power of two; values <8 remain exact.
   // 0 is a separate class. Integer shifts avoid floating-point overhead.
   static uint64_t band(uint64_t v) {
      const unsigned shift=v>=8?61u-static_cast<unsigned>(__builtin_clzll(v)):0u;
      return (uint64_t(shift)<<3)|(v>>shift);
   }
   static signature_t classify(signature_t s) {
      s[0]=band(s[0]);s[1]=band(s[1]);
      return s;
   }
   static bool same_structure(const signature_t &a,const signature_t &b) {
      for(unsigned i=2;i<a.size();++i) if(a[i]!=b[i])return false;
      return true;
   }
   bool live(const slot &s,uint64_t now) const {
      return s.token && now>=s.last && now-s.last<=ttl;
   }
   slot *find(uint64_t hash,uint64_t now) {
      for(auto &s:slots) if(live(s,now)&&s.hash==hash) return &s;
      return nullptr;
   }
   unsigned active(uint64_t now) const {
      unsigned n=0;
      for(const auto &s:slots) n+=live(s,now);
      return n;
   }
   static bool current(const load_state &b,uint64_t now){
      return b.policy.generation && now>=b.policy.start &&
             now-b.policy.start<m55_b38_policy::window_ns;
   }
   static bool useful(const load_state &b,uint64_t now){
      return current(b,now)&&(b.negative||b.policy.comparable(now)||
         (b.policy.sys.n>=3&&b.policy.sys.mean(b.policy.sys.ticks)>=19200));
   }
   bool protected_slot(const slot &s,uint64_t now) const {
      for(const auto &b:s.loads)if(useful(b,now))return true;
      return false;
   }
   bool discover(uint64_t hash,uint64_t ticks,uint64_t now) {
      if(!ticks || ticks>m55_b38_policy::cap_ticks) return false;
      ++n_observed;
      if(auto *s=find(hash,now)){
         s->score=(3*s->score+ticks)/4;s->last=now;return false;
      }
      if(ticks<19200)return false;
      slot *candidate=nullptr;
      for(auto &s:slots){
         if(!live(s,now)){candidate=&s;break;}
         if(protected_slot(s,now))continue;
         if(!candidate||s.score<candidate->score)candidate=&s;
      }
      if(!candidate){++n_protected;return false;}
      if(live(*candidate,now)&&ticks<=candidate->score+candidate->score/4)return false;
      *candidate={};
      candidate->hash=hash;candidate->score=ticks;candidate->last=now;candidate->token=++serial;
      ++n_admitted;return true;
   }
   struct selection {load_state *load=nullptr; uint64_t trial_generation=0;};
   selection select(slot &s,const signature_t &raw,uint64_t now) {
      auto sig=classify(raw);
      load_state *target=nullptr;
      bool structural=false;
      for(auto &b:s.loads){
         if(!b.policy.generation)continue;
         structural|=same_structure(sig,b.policy.sig);
         if(b.policy.sig==sig&&current(b,now)){
            b.last=now;++n_reused;return {&b,0};
         }
      }
      ++n_trial;
      probation *t=nullptr,*victim=nullptr;
      for(auto &q:s.trials){
         const bool live=q.generation&&now>=q.last&&now-q.last<=trial_ttl;
         if(live&&q.sig==sig){t=&q;break;}
         if(!victim||!live||(victim->generation&&q.last<victim->last))victim=&q;
      }
      if(!t){
         t=victim;
         if(t->generation)++n_trial_drop;
         *t={};t->sig=sig;t->generation=++epoch;
      }
      t->last=now;
      if(t->calls<65535)++t->calls;
      if(t->n>=2&&t->ticks/t->n>=19200&&t->calls>=min_calls){
         for(auto &b:s.loads){
            if(!current(b,now)){target=&b;break;}
            // Preserve useful classes for their window; avoid evicting recent
            // unproven classes before they have had time to collect feedback.
            if(useful(b,now)||now<b.last||now-b.last<2'000'000'000ull)continue;
            if(!target||b.last<target->last)target=&b;
         }
         if(target){
            if(target->policy.generation){
               if(current(*target,now))++n_evicted;
               else ++n_expired;
            }else ++n_cold;
            if(structural)++n_new_load;else ++n_new_structure;
            *target={};target->policy.reset(sig,now);
            target->policy.generation=++epoch;target->last=now;
            *t={};++n_promoted;
            return {target,0};
         }
         ++n_protected;
      }
      // Two cost observations minimum. Cheap classes are retested at 1/128
      // after admission is refused. No additional GMEM experiments here.
      if(t->calls>=min_calls){
         const bool cheap=t->n>=2&&t->ticks/t->n<19200;
         if(cheap)++n_cheap;
         const unsigned step=cheap?128:16;
         if((!t->issued||t->calls-t->issued>=step)&&t->calls<65535){
            t->issued=t->calls;
            return {nullptr,t->generation};
         }
      }
      return {};
   }
   bool observe_trial(uint64_t hash,uint64_t gen,uint64_t ticks,uint64_t now){
      auto *s=find(hash,now);
      if(!s||!gen||!ticks||ticks>m55_b38_policy::cap_ticks)return false;
      for(auto &t:s->trials){
         if(t.generation!=gen||now<t.last||now-t.last>trial_ttl)continue;
         if(t.n>=2){t.ticks=(t.ticks/2)+ticks;t.n=2;}
         else{t.ticks+=ticks;++t.n;}
         ++n_trial_samples;return true;
      }
      return false;
   }
   bool permit_probe(){
      if(eligible-last_probe<32){++n_denied;return false;}
      last_probe=eligible;++n_probe;return true;
   }
   m55_b38_policy::decision choose(load_state &b,uint64_t now,bool explore){
      auto &p=b.policy;
      if(b.negative){
         ++p.seq;++n_suppressed;
         return {false,p.seq%32==0,false,false,p.generation};
      }
      auto d=p.choose(p.sig,now);
      if(!explore&&d.gmem){++n_control;d.gmem=false;d.probe=false;d.learned=false;}
      if(d.probe&&!permit_probe()){d.gmem=false;d.probe=false;}
      n_learned+=d.learned&&d.gmem;
      return d;
   }
   load_state *observe(uint64_t hash,uint64_t gen,bool gm,uint64_t ticks,
                       uint64_t samples,uint64_t now){
      auto *s=find(hash,now);
      if(s){
         for(auto &b:s->loads){
            if(b.policy.generation!=gen || !gen)continue;
            auto &p=b.policy;
            if(!p.observe(gen,gm,ticks,samples,now))break;
            ++b.accepted;++n_accepted;
            // Latch negative evidence for the remainder of this 15s class window.
            if(!b.negative&&p.comparable(now)&&
               p.gm.mean(p.gm.ticks)>=p.sys.mean(p.sys.ticks)){
               b.negative=true;++n_negative;
            }
            return &b;
         }
      }
      ++n_stale;return nullptr;
   }
   void clear_interval(){
      n_active=n_probe=n_denied=n_learned=n_admitted=n_observed=n_reused=0;
      n_new_load=n_new_structure=n_expired=n_evicted=n_cold=0;
      n_negative=n_suppressed=n_stale=n_accepted=0;
      n_trial=n_trial_samples=n_cheap=n_protected=n_promoted=n_trial_drop=n_control=0;
   }
};
'''
old_def=old_registry.strip().replace("struct m55_b40_registry {","struct tu_autotune::m55_b39_registry {",1)
new_def=registry.strip().replace("struct m55_b41_registry {","struct tu_autotune::m55_b39_registry {",1)
flag="static constexpr bool m55_b41_explore = "+("true" if profile=="smart" else "false")+";"
replace(old_def,flag+"\n"+new_def)
replace("   bool m55_b39_discovered = false;","   bool m55_b39_discovered = false;\n   uint64_t m55_b41_trial = 0;")
replace("   bool m55_b39_eligible = false;\n   if (device->physical_device->dev_id.chip_id", "   bool m55_b39_eligible = false;\n   uint64_t m55_b41_trial = 0;\n   if (device->physical_device->dev_id.chip_id")
replace("""               auto &load=reg.select(*candidate,sig,now);
               auto d=reg.choose(load,now);
               m55_b38_mode=d.gmem?render_mode::GMEM:render_mode::SYSMEM;
               if (d.sample) {
                  config.m55_enable_sample_timestamp();
                  m55_b38_generation=d.generation;
                  if(d.probe||d.learned)
                     mesa_logi("[M55 B40 PICK] hash=%016" PRIx64 " generation=%" PRIu64
                               " token=%" PRIu64 " gmem=%u probe=%u learned=%u draws=%u",
                               key.hash,d.generation,candidate->token,unsigned(d.gmem),
                               unsigned(d.probe),unsigned(d.learned),rp_state->drawcall_count);
               }""",
"""               const auto selection=reg.select(*candidate,sig,now);
               if(selection.load){
                  auto d=reg.choose(*selection.load,now,m55_b41_explore);
                  m55_b38_mode=d.gmem?render_mode::GMEM:render_mode::SYSMEM;
                  if(d.sample){
                     config.m55_enable_sample_timestamp();
                     m55_b38_generation=d.generation;
                     if(d.probe||d.learned)
                        mesa_logi("[M55 B41 PICK] hash=%016" PRIx64 " generation=%" PRIu64
                                  " token=%" PRIu64 " gmem=%u probe=%u learned=%u draws=%u",
                                  key.hash,d.generation,candidate->token,unsigned(d.gmem),
                                  unsigned(d.probe),unsigned(d.learned),rp_state->drawcall_count);
                  }
               }else if(selection.trial_generation){
                  config.m55_enable_sample_timestamp();
                  m55_b41_trial=selection.trial_generation;
               }""")
replace("""               mesa_logi("[M55 B40 STAT] eligible=%" PRIu64 " active_calls=%u slots=%u"
                         " probes=%u denied=%u learned_gmem=%u reuse=%u new_load=%u new_structure=%u"
                         " expired=%u evicted=%u cold=%u negative=%u suppressed=%u stale=%u accepted=%u"
                         " admitted=%u observed=%u",
                         reg.eligible,reg.n_active,reg.active(now),reg.n_probe,reg.n_denied,
                         reg.n_learned,reg.n_reused,reg.n_new_load,reg.n_new_structure,
                         reg.n_expired,reg.n_evicted,reg.n_cold,reg.n_negative,reg.n_suppressed,
                         reg.n_stale,reg.n_accepted,reg.n_admitted,reg.n_observed);""",
"""               mesa_logi("[M55 B41 STAT] profile=%s eligible=%" PRIu64 " active_calls=%u slots=%u"
                         " probes=%u denied=%u learned_gmem=%u reuse=%u new_load=%u new_structure=%u"
                         " expired=%u evicted=%u cold=%u negative=%u suppressed=%u stale=%u accepted=%u"
                         " admitted=%u observed=%u trial=%u trial_samples=%u cheap=%u protected=%u"
                         " promoted=%u trial_drop=%u control=%u",
                         m55_b41_explore?"smart":"control",reg.eligible,reg.n_active,reg.active(now),
                         reg.n_probe,reg.n_denied,reg.n_learned,reg.n_reused,reg.n_new_load,reg.n_new_structure,
                         reg.n_expired,reg.n_evicted,reg.n_cold,reg.n_negative,reg.n_suppressed,
                         reg.n_stale,reg.n_accepted,reg.n_admitted,reg.n_observed,
                         reg.n_trial,reg.n_trial_samples,reg.n_cheap,reg.n_protected,
                         reg.n_promoted,reg.n_trial_drop,reg.n_control);""")
replace("[M55 B40 LOCK]","[M55 B41 LOCK]")
replace("   (*rp_ctx)->m55_b39_eligible = m55_b39_eligible;","   (*rp_ctx)->m55_b39_eligible = m55_b39_eligible;\n   (*rp_ctx)->m55_b41_trial = m55_b41_trial;")
replace("         if(valid && ((discover && entry.sysmem) || (learn && entry_config.test(metric_flag::SAMPLES)))) {",
"""         const uint64_t trial=entry.m55_b41_trial;
         entry.m55_b41_trial=0; // at most once per recorded entry
         if(valid && ((discover && entry.sysmem) || (trial && entry.sysmem) ||
                      (learn && entry_config.test(metric_flag::SAMPLES)))) {""")
replace("               if(learn&&entry_config.test(metric_flag::SAMPLES)){",
"""               if(trial&&entry.sysmem)
                  reg.observe_trial(hash,trial,ticks,now);
               if(learn&&entry_config.test(metric_flag::SAMPLES)){""")
replace("[M55 B40 HOT]","[M55 B41 HOT]")
replace("[M55 B40 OBS]","[M55 B41 OBS]")
restored=s
for a,b in reversed(changes):
    assert restored.count(b)==1
    restored=restored.replace(b,a,1)
assert restored==old
# Both variants may differ only in this compile-time runtime-policy switch.
canonical=s.replace(flag,"static constexpr bool m55_b41_explore = PROFILE;")
test=r'''
#include <array>
#include <cassert>
#include <cstdint>
#include <cstdio>
'''+policy+registry+r'''

int main(){
   using R=m55_b41_registry;
   R r; uint64_t now=100;
   assert(r.discover(1,100000,now));auto *s=r.find(1,now);assert(s);
   R::signature_t a{};a[0]=128;a[1]=1024;a[2]=1920;
   auto warm=[&](R::signature_t sig,uint64_t cost){
      R::selection q;
      for(unsigned i=0;i<40;i++){
         q=r.select(*s,sig,++now);
         if(q.load)return q.load;
         if(q.trial_generation)assert(r.observe_trial(1,q.trial_generation,cost,now));
      }
      return (R::load_state*)nullptr;
   };
   // Unique singletons cannot displace complete histories.
   for(unsigned i=0;i<100;i++){auto z=a;z[2]=100+i;auto q=r.select(*s,z,++now);assert(!q.load&&!q.trial_generation);}
   assert(r.n_promoted==0);
   auto *x=warm(a,100000);assert(x&&r.n_promoted==1);
   auto gen=x->policy.generation;
   auto b=a;b[0]=140;b[1]=1100;assert(r.select(*s,b,now).load==x);
   for(int i=0;i<5;i++){
      assert(r.observe(1,gen,false,100000,1000,now));
      assert(r.observe(1,gen,true,120000,1000,now));
   }
   assert(x->negative);
   for(int i=0;i<128;i++){++r.eligible;assert(!r.choose(*x,now,true).gmem);}
   auto cheap=a;cheap[2]=640;assert(!warm(cheap,1000));assert(r.n_cheap);
   auto c=a;c[2]=1280;auto *y=warm(c,100000);assert(y&&y!=x);
   auto g=y->policy.generation;
   for(int i=0;i<5;i++){
      assert(r.observe(1,g,false,100000,1000,now));
      assert(r.observe(1,g,true,60000,1000,now));
   }
   assert(y->policy.prefer_gmem(now));
   assert(!r.choose(*y,now,false).gmem&&r.n_control==1);
   assert(r.choose(*y,now,true).gmem);
   auto d=a;d[2]=800;auto *z=warm(d,100000);assert(z);
   auto e=a;e[2]=400;assert(!warm(e,100000));
   assert(r.n_protected&&r.n_promoted==3);
   assert(r.select(*s,a,now).load==x&&x->policy.generation==gen);
   uint64_t prev=r.eligible;r.last_probe=prev;unsigned count=0;
   for(unsigned i=0;i<4096;i++){++r.eligible;if(r.permit_probe()){assert(r.eligible-prev>=32);prev=r.eligible;++count;}}
   assert(count==128);
   now+=m55_b38_policy::window_ns; r.discover(1,100000,now);
   assert(!r.observe(1,gen,false,100000,1000,now));
   auto *f=warm(a,100000);assert(f&&f->policy.generation>gen&&!f->negative);
   puts("PASS: B41 recurrence and measured cost gates, bounded probation, protected history, cheap rejection, stale epoch, control, probe budget");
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
(recipe.parent/"m55-b41-admission.patch").write_text(patch)
(recipe.parent/"m55-b41-admission-test.cc").write_text(test)
(recipe.parent/"m55-b41-audit.json").write_text(json.dumps({
    "profile":profile,"base_cache_build_id":identity,"audited_source":"src/freedreno/vulkan/tu_autotune.cc",
    "before_sha256":hashlib.sha256(old.encode()).hexdigest(),
    "after_sha256":hashlib.sha256(s.encode()).hexdigest(),
    "normalized_sha256":hashlib.sha256(canonical.encode()).hexdigest(),
    "header_sha256":hashlib.sha256(header.encode()).hexdigest(),
    "patch_sha256":hashlib.sha256(patch.encode()).hexdigest(),
    "scope":"FD644 runtime admission only, no shader or cache format change",
    "host_test":"passed"
},indent=2)+"\n")
print("PASS: B41 exact B40 lineage and measured selective admission: "+profile,file=sys.stderr)
print(identity)
