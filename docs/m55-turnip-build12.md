# M55 Turnip Build 12 — GMEM Cache
Parent Build 11 0997c400e945a8e208040ee57371d8dcc975843c; Mesa pinned c5ef4bdfabf2e1a76d5e41ab8e5d75ddbc121275, NDK r29, Android API 28, ARM64/KGSL. Standalone driver ZIP, not an APK. No system driver replacement.

## Changes
- Recover FD644-only prefer_gmem from Build 05. Existing Mesa safety checks, explicit environment overrides and non-bandwidth app profiles stay intact. Not forced GMEM. Historical user report of 28 FPS at 1080p is not a controlled benchmark.
- Build 11's Android private cache recognized only com.botwrecomp.android, whereas the M55 app ID is com.botwrecomp.android.m55.v2. Recognize both exact main process names, primary user only, verify uid/euid and owned writable real cache directory. No shared storage, root or permission changes. Preserve explicit Mesa cache settings and 256M default disk budget. Log activation for both packages. This is Mesa's cache, separate from the application's Vulkan pipeline cache.
- Keep FD644/KGSL 512 KiB pipeline BO allocator, upstream adaptive IR3 Wave64/128, Cortex-A710 tune, normal LRZ/UBWC behavior, baseline without experimental unified patches. No forced clocks, unsafe cache/sync suppression, feature spoofing, reduced quality, new KGSL recovery or changes to app code.
- CI host C test extracts actual patched package selection and tests exact matching; Android ownership checks statically checked; ZIP validates flat layout. Publish standalone ZIP, checksum, source transform and patch. Build 05/11 remain intact.

## Research basis and next steps
Mesa Freedreno docs https://docs.mesa3d.org/drivers/freedreno.html (autotune); Khronos mobile tile guide https://docs.vulkan.org/guide/latest/tile_based_rendering_best_practices.html (bandwidth); Dolphin https://dolphin-emu.org/docs/guides/performance-guide/ and PPSSPP https://github.com/hrydgard/ppsspp/blob/master/docs/shader-compilation.md (cache and shader scheduling); Android https://developer.android.com/games/sdk/frame-pacing/ (app pacing); https://github.com/mamcjr/TOTKDroid/blob/main/docs/TOTK-PORT.md (UBWC and memory). These inform design, not copied proprietary code. App-level pacing, descriptor recycling and heap uploads require separate app work; no claim a driver alone fixes them.

## Validation
Compare Build 11 and Build 12 at identical app, save, resolution, driver settings and starting temperature, first run and repeated run. Record FPS median, 1% low or frame-time percentiles, RAM, thermal readings, crashes and cache hit/miss stats. Confirm logs indicate cache active in M55 package. Cache routing fix and GMEM preference are two changes; use Mesa autotune override for isolation if available. Build 12 not yet tested on device; GMEM preference may regress compute-heavy scenes. 
