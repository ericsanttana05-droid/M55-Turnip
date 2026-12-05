# M55 Turnip Build 13 — Command Stream

Direct parent Build 12 9cc03b9f5e8341521fcfd6c9c6e3bb5be436312e; same Mesa c5ef4bdfabf2e1a76d5e41ab8e5d75ddbc121275, Android ARM64/KGSL, NDK r29, API 28. App V7.0 unchanged.

## Evidence
V7.0 + Build 12 log: 664 lines, 4,840 frames, normal window closed at 23:50:00.031, no fatal GPU error in this session. Last interval 12.9 FPS, 87913 draws, 581 flushes, 454.7 MB uploads, 1184 MB GPU allocations. The log does not measure command BO allocation count or prove driver allocation is the bottleneck. The game's CPU global-memory copies (no heap import, 128 MB max storage range) are application-side. Do not falsify Vulkan limits or force heap import; no claim of reducing the upload counter through this patch.

## Isolated change
Pinned Mesa tu_cmd_buffer.cc initializes the two main/draw streams at 4096 DWORDs (16 KiB); tu_cs.cc doubles allocations when needed, and reset retains the last BO. Experiment: 8192 DWORDs (32 KiB) for these two streams only on exact FD644 chip 0x06060201/KGSL. Other streams and drivers unchanged. Initial allocation is lazy; possible extra 32 KiB total per command buffer with both streams allocated, not a total memory cap. Larger initial buffers may reduce early allocation/growth or waste memory on small workloads; benefit may diminish after warm-up. M55_TURNIP_CS32=0 restores initial sizes through app driver environment (restart). No changes to KGSL ioctls, fence synchronization, allocator lifetime, cache barriers, compiler, GMEM, UBWC, LRZ or pipeline BO pool. Build 12's cache fix, default GMEM preference and adaptive IR3 remain.

## Verification
Exact upstream anchors and host C++ test for chip/backend and override. Keep Build 12 cache test, ZIP checks, standalone release and full patch. No device benchmark or Android Vulkan correctness claim. Compare identical V7.0 app, save, resolution, mod and driver settings, warm/cold runs and 10+ minutes gameplay. Measure RAM/PSS, FPS, frametimes, GPU temperature, and if available logcat for Mesa activation line. If no gain or more memory, use override or Build 12. Future app-side copy reduction is separate; do not modify app in this release.
