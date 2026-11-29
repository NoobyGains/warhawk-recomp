"""Explore the Warhawk 01.50 guest RSX and native D3D12 frame pipeline."""

import argparse
import csv
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys


DEFAULT_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_ROOT = Path("D:/tmp/integration-20261128")
BACKEND_ROOT = INTEGRATION_ROOT / "cand" / "ps3recomp-9"
CAPTURE_ROOT = INTEGRATION_ROOT / "caps"
INVENTORY = Path("work/re/full-pass/dives/render-passes.tsv")
DECOMP = Path("work/re/full-pass/decomp/c")
SPINE = "work/re/full-pass/spine/SPINE.md"
MATERIALS = "work/re/full-pass/dives/codex/dive-render-materials.md"
RENDERER = "work/team/lead-20261128/renderer/STATE-FOR-RESUME.md"
EXPOSURE = "work/team/resume-20261129/shaders/REPORT.md"
PPU_RENDER = "work/team/resume-20261129/ghidra-render/REPORT.md"
REFINED_PASS_ROWS = frozenset((7, 8))
D3D = "libs/video/rsx_d3d12_backend.c"
GCM = "libs/video/cellGcmSys.c"
RSX = "libs/video/rsx_commands.c"


@dataclass(frozen=True)
class Stage:
    id: str
    title: str
    guest: tuple[tuple[str, str], ...]
    host: tuple[tuple[str, str, int], ...]
    depends_on: tuple[tuple[str, str], ...]
    inputs: str
    outputs: str
    condition: str
    evidence: str
    inventory_rows: tuple[int, ...] = ()
    aliases: tuple[str, ...] = ()
    checks: tuple[tuple[str, tuple[str, ...]], ...] = ()


REPLAY = (D3D, "render_frame_body", 8423)
TARGET = (D3D, "off_rt_get_loc", 7324)
DEPTH = (D3D, "ds_convert", 7820)
SCISSOR = (D3D, "render_frame_body / RSSetScissorRects", 9482)
SOURCE_HASHES = {
    D3D: "c089a90848e052e95e0423cf83471e4858bbf5e46857b76e4b1cbfbbbead5d53",
    GCM: "56b80b6088936defd05463dcf70f1202eae7d747e987d4cd8ae3e1103da65542",
    RSX: "434584181b3792ea6813971c2b5487e6b5ea7b76a0a460ef74bbcc4b923081a3",
}


STAGES = (
    Stage("frame", "Guest frame and world selection",
          (("003C1C90", "RTApp::frame"), ("0014AB70", "GameApp::renderWorld"),
           ("0014A120", "GameApp::renderGameWorld"), ("00147D20", "GameApp::renderMenuWorld")),
          ((GCM, "cellGcm_rsx_process_fifo", 2332),), (),
          "Game update, visible world and active level.",
          "Guest world lists, post-processing work and the frame-end job wait.",
          "Gameplay selects renderGameWorld. The menu path builds a different world list.", SPINE),
    Stage("viewports", "Per-player and split viewports",
          (("00075B58", "SetMPViewports"), ("0042F090", "Viewport_GetRectangle"),
           ("002B9718", "HudWeaponAimOverlay draw viewport")),
          (SCISSOR,), (("frame", "active local views"),),
          "Local player/view assignment, viewport and safe area.",
          "Per-view positions, scissors, render work and HUD presentation.",
          "Mode and active local views change rectangles. Run 185 has two 608×684 scissors. Run 191 is solo.", SPINE,
          aliases=("split", "split screen", "scissor")),
    Stage("materials", "World render queues and material programs",
          (("00014430", "World_Render"), ("004198F0", "QueueRenderItem"), ("0041BE18", "EndQueueCollection"),
           ("0041B5F8", "DrawMainQueue"), ("00422188", "Material_BindForDraw"),
           ("00430188", "FPConstMgr::SubmitPermutationJob"), ("00418678", "Shader_LoadBuiltInPrograms")),
          ((D3D, "d3d12_set_shader", 12038), (D3D, "buffered guest FP translation", 5556),
           (D3D, "rsx_vp_decompile call", 4501)),
          (("viewports", "queues are collected per view"),),
          "Mesh pass variants, camera/object transforms, textures, VP/FP constants, SPU sort and shader-permutation work.",
          "Ordered draw queues and guest shader/state packets. Native replays guest VP/FP as HLSL/PSOs.",
          "Sort uses CPU or SPU based on settings and record count. FP constants can have per-draw instances.",
          MATERIALS, (4,)),
    Stage("primary_texture_materials", "Primary texture material sampler",
          (("00420B98", "Material_SetPrimaryTextureDescriptor"),
           ("00422188", "Material_BindForDraw, raw binding type 0x35")),
          (TARGET,), (("materials", "the material record selects the sampler unit"),),
          "The frame installs the scene color descriptor and can replace it with the previous post target.",
          "Raw type 0x35 emits the primary sampler words beginning at 0x00BBDD0C.",
          "The static switch subtracts 3. Raw 0x35 selects Ghidra's case 0x32 at 0x00422B90.",
          PPU_RENDER, aliases=("primary texture sampler", "material binding 0x35", "raw material opcode 0x35",
                               "0x35", "0x00422B90", "0x00BBDD0C")),
    Stage("fifo", "Guest GCM command submission and RSX FIFO",
          (("0040A678", "Gcm_BindShaderAndRenderState"), ("004D20A0", "Gcm_SetVertexProgramLoad"),
           ("004D2860", "Gcm_SetFragmentProgram")),
          ((GCM, "gcm_rsx_process_fifo_unlocked", 2532), (RSX, "rsx_process_method", 519),
           (RSX, "register state to backend draw callbacks", 988)),
          (("materials", "guest PPU and SPU emit or fill command lists"),),
          "Mapped guest command words, PUT/GET and state/transfer/draw methods.",
          "Ordered method execution and D3D12 backend draw/clear state.",
          "Guest command work and host FIFO service can overlap. Dependencies describe data flow and prerequisites.",
          "kb/renderer-readiness.md", aliases=("rsx", "nv4097", "command buffers", "gcm")),
    Stage("native_targets", "D3D12 scene targets, zeta and texture aliases",
          (("003C18D0", "Guest surface initialization"), ("0041C1F0", "RenderTexture begin")),
          ((D3D, "d3d12_set_render_target", 10245), TARGET, (D3D, "off_ds_get", 7648), DEPTH, REPLAY),
          (("fifo", "records carry render-target, texture and depth state"),),
          "RSX color offsets and DMA location, MRT, zeta, formats and render/texture views.",
          "Host draw records, D3D12 resources, independent depth-copy slots and sampled views.",
          "Render target vs sampled texture path follows location/layout. 0133 deswizzles the cloud source. "
          "Candidate-9 0134 refreshes sampled bound depth by default. RSX_DEPTH_LIVE_COPY=0 selects the previous rule.",
          RENDERER, aliases=("zeta", "host depth", "render target", "rtv", "dsv")),
    Stage("reflection", "Offscreen reflection pass",
          (("00418E48", "RenderTexture around world list"), ("0041C758", "RenderTexture end")),
          (TARGET, REPLAY), (("native_targets", "valid offscreen target"),),
          "Reflection world queue and level materials.",
          "Reflection color surface sampled by water.",
          "World/scene dependent. The emitter-to-offset association is inferred from call order and water's texture dependency.",
          INVENTORY.as_posix(), (1,), checks=(("rt", ("0x0E3D0000",)),)),
    Stage("shadow", "Shadow map generation and sampleable depth",
          (("00423930", "Shadow surfaces and per-chunk world lists"), ("004236A0", "Zeta descriptors")),
          (TARGET, (D3D, "off_ds_get", 7648), DEPTH),
          (("native_targets", "depth target and sampled depth view"),),
          "Visible caster geometry and per-view shadow work.",
          "Two observed 1024×1024 shadow maps at offsets 0x0E5D0000 and 0x0E9D0000.",
          "The captures contain both maps. Exact cascade-to-target ordering is unresolved.",
          INVENTORY.as_posix(), (2,), aliases=("depth maps", "shadow maps"),
          checks=(("rt", ("0x0E5D0000", "0x0E9D0000")), ("cmask", ("0",)))),
    Stage("scene_depth", "Scene depth and occluder work",
          (("0041B5F8", "DrawMainQueue depth mode"), ("004252F0", "SpuOcclusion")),
          ((D3D, "off_ds_get", 7648), DEPTH, REPLAY),
          (("native_targets", "the scene depth target is bound"),),
          "World geometry and occlusion job results.",
          "Scene zeta at 0x0D110000 in the saved draws.",
          "Depth-only draw signature is based on color mask and bound scene zeta. The exact occlusion role of every draw is inferred.",
          INVENTORY.as_posix(), (3,),
          checks=(("rt", ("0x0C210000",)), ("zeta", ("0x0D110000",)), ("cmask", ("0",)))),
    Stage("scene_lighting", "Scene geometry, material lighting and transparency",
          (("0041B5F8", "RenderMiser draw queue"), ("00427010", "StaticMesh"), ("00427E58", "Subdivision"),
           ("00424680", "Skinner"), ("0042C950", "Vegetation"), ("0044EBE0", "Decals"),
           ("00443CC8", "Particles"), ("00455268", "Lightning")),
          ((D3D, "d3d12_draw_indexed", 11661), (D3D, "d3d12_draw_arrays", 11383), REPLAY),
          (("materials", "per-draw program and geometry"), ("scene_depth", "depth-test inputs"),
           ("shadow", "if sampled by the active material")),
          "Meshes, skinning/subdivision/vegetation output, depth, shadow textures and material bindings.",
          "Lit scene color at 0x0C210000, with shadow textures observed on qualifying scene draws.",
          "Lighting evidence comes from the material draw path. Any separate lighting paths remain unverified.",
          MATERIALS, (4, 6, 9), aliases=("terrain", "world geometry", "lights", "lighting"),
          checks=(("rt", ("0x0C210000",)), ("t2", ("0x0E5D0000",)), ("t3", ("0x0E9D0000",)))),
    Stage("water", "Water and shore strips",
          (("00459300", "WaterWaves draw strips"), ("00458E30", "Water job submission")),
          (TARGET, REPLAY), (("reflection", "water samples the reflection when enabled"),
                            ("scene_lighting", "composites into the scene target")),
          "Water SPU output, water vertex program and reflection texture.",
          "Water/shore shading in the scene buffer.",
          "Visible water selects water_shore or water FP branch.", INVENTORY.as_posix(), (5,),
          checks=(("rt", ("0x0C210000",)), ("fp", ("0x00A4DE81", "0x00A4D901")))),
    Stage("clouds", "Cloud atlas and soft sky quads",
          (("00447048", "Clouds::DrawAtlasBlendQuad"), ("00447520", "Clouds::DrawAtlasTileTransfer"),
           ("00446158", "Clouds SPU job submission")),
          (TARGET, DEPTH, REPLAY),
          (("scene_depth", "soft edge unit samples scene depth"), ("scene_lighting", "blend into scene as visible")),
          "Cloud atlas 0x00CA2E80 and scene depth 0x0D110000 in observed draws.",
          "Alpha-tested/blended clouds in scene and reflection passes.",
          "Atlas may be generated once and reused. Local video-memory fill at guest 0xC0CA2E80 was measured in 215/216.",
          RENDERER, (4,), aliases=("sky", "cloud atlas", "soft clouds"),
          checks=(("fph", ("0x875DBC02",)), ("t0", ("0x00CA2E80",)), ("t1", ("0x0D110000",)))),
    Stage("scene_copy", "Shared 128×128 scene-color copy",
          (("003C18D0", "RTApp::initSurfaces"), ("0014A120", "GameApp::renderGameWorld"),
           ("0041C818", "RenderTexture::DrawTexturedRectangle")), (TARGET, REPLAY),
          (("scene_lighting", "samples scene color"), ("water", "world path draws water before copying")),
          "Scene 0x0C210000 and primtex.",
          "Color target 0x02A2B400, allocated at RTApp+0x414, with a scissor scaled from each view.",
          "GameApp calls the copy at 0x0014AA58 after water and before the primary flare path. The target must be available.",
          PPU_RENDER, (7,), aliases=("unknown", "first 128 copy", "unknown_scene_copy", "0x0014AA58"),
          checks=(("rt", ("0x02A2B400",)), ("fp", ("0x00A4D681",)), ("t0", ("0x0C210000",)),
                  ("fph", ("0xCD2CF177",)))),
    Stage("scene_copy_materials", "Shared scene-color material sampler",
          (("00420F90", "Material_InitializeSharedTextures"),
           ("00422188", "Material_BindForDraw, raw binding type 0x38")),
          (TARGET,), (("scene_copy", "the material descriptor names the shared copy target"),),
          "The 128×128 target's descriptor is copied to 0x00BBDD74. Raw type 0x38 uses the sampler words at 0x00BBDD84.",
          "Selects the texture unit encoded by the material.",
          "The static switch subtracts 3. Raw 0x38 selects Ghidra's case 0x35 at 0x00422AC0. "
          "The archive scan and saved split and solo captures leave actual uses unobserved.",
          PPU_RENDER, aliases=("scene color material", "scene copy sampler", "material binding 0x38",
                               "raw material opcode 0x38", "decompiler case 0x35",
                               "0x38", "0x00422AC0", "0x00BBDD74", "0x00BBDD84")),
    Stage("world_flares", "World-space sun glare and primary flare test",
          (("004535D8", "LensFlare_DrawAuxiliaryFlareQuad"), ("00453A30", "LensFlare_DrawPrimaryFlareQuad")),
          (TARGET, SCISSOR, REPLAY), (("scene_copy", "world renderer reaches the flare path after the copy"),),
          "World view, light environment and flare textures.",
          "Sun glare and primary flare test into scene 0x0C210000 (solo 191 op595 and op596).",
          "Flare state and light settings gate the work. Material-based sun sprites can have other signatures.",
          PPU_RENDER, (8,), aliases=("world lens flare", "sun sprites", "sun glare"),
          checks=(("rt", ("0x0C210000",)), ("fp", ("0x00A50581", "0x00A50801")))),
    Stage("exposure_analysis", "Per-view exposure crop and guest write-back",
          (("0043A970", "DynamicGamma analysis submit"), ("00414088", "Prim textured copy")),
          ((D3D, "rt_wb_queue_all", 8272), (D3D, "rt_wb_flush", 8376), TARGET),
          (("scene_lighting", "pre-gamma color"), ("viewports", "crop and state per view"),
           ("water", "if drawn"), ("clouds", "if drawn")),
          "Scene color and per-view UV crop, main-memory render targets and DMA input of SPU job 215.",
          "128×128 sample at 0x02A44080, plus 0x02A54180 in the split capture. Adapted curves in per-view guest records.",
          "Exposure follows guest enable state. Native main-memory write-back can be disabled. Exact SPU consume time remains open.",
          EXPOSURE, (10,), aliases=("auto exposure", "exposure writeback", "histogram"),
          checks=(("rt", ("0x02A44080", "0x02A54180")), ("fp", ("0x00A4D681",)), ("t0", ("0x0C210000",)))),
    Stage("exposure_resolve", "Dynamic Gamma resolve",
          (("00438108", "DynamicGamma/ColorGrade resolve"), ("0043A160", "DynamicGamma::SetEnabled")),
          (TARGET, SCISSOR, REPLAY),
          (("exposure_analysis", "adapted per-view curve from the most recently visible job output"),),
          "Pre-gamma scene and per-view low/high/exponent.",
          "Color at 0x0E010000. Split draws share target and viewport size but have distinct scissors and curves.",
          "DynamicGamma enable is separate from the final display-correction shader. Runs 185 and 191 both captured this resolve.",
          EXPOSURE, (11,), aliases=("dynamic gamma", "exposure", "tone mapping"),
          checks=(("rt", ("0x0E010000",)), ("fp", ("0x00A4FB01",)))),
    Stage("light_shaft_zoom", "Light-shaft zoom",
          (("00451498", "GodRays zoom pass, FP slot 0x1F"),),
          (TARGET, SCISSOR, REPLAY), (("exposure_resolve", "early post-chain draw path"),),
          "Retained light-shaft downsample at 0x00C52E80.",
          "128×128 shaft buffer at 0x00C56E80 (solo 191 op647).",
          "The zoom draws before the downsample update in these solo frames.",
          PPU_RENDER, aliases=("god rays zoom", "unknown_auxiliary", "unknown auxiliary"),
          checks=(("rt", ("0x00C56E80",)), ("fp", ("0x00A51C81",)), ("t0", ("0x00C52E80",)))),
    Stage("light_shafts_flares", "Post-chain light shafts and lens flares",
          (("00453110", "LensFlare::DrawFlareSprites"), ("00450720", "GodRays::DrawActiveViewQuads")),
          (TARGET, SCISSOR, REPLAY), (("exposure_resolve", "blends into the exposure-resolved scene"),
                                    ("light_shaft_zoom", "shaft composite samples the zoom target")),
          "Flare assets, zoomed shafts at 0x00C56E80 and visibility at 0x00C52C80.",
          "Flare sprites and shafts blend into 0x0E010000 (solo 191 op648 and op649).",
          "Shaft strength and view flags gate drawing. The later visibility pass refreshes the sampled target.",
          PPU_RENDER, aliases=("god rays", "lens flare", "post flare"),
          checks=(("rt", ("0x0E010000",)), ("fp", ("0x00A51081", "0x00A51E81")), ("t1", ("0x00C52C80",)))),
    Stage("light_shaft_downsample", "Light-shaft downsample update",
          (("00451998", "GodRays downsample pass, FP slot 0x1E"),),
          (TARGET, REPLAY), (("scene_lighting", "reads scene color together with the shaft mask"),),
          "Shaft mask and scene color at 0x0C210000.",
          "64×64 sample at 0x00C52E80 (solo 191 op650).",
          "The observed frame updates this target after zoom and composites.",
          PPU_RENDER, aliases=("god rays downsample", "unknown_auxiliary", "unknown auxiliary"),
          checks=(("rt", ("0x00C52E80",)), ("fp", ("0x00A51581",)), ("t1", ("0x0C210000",)))),
    Stage("flare_visibility", "Lens-flare visibility sample update",
          (("00454330", "LensFlare_DrawVisibilitySamplePass, FP slot 0x1B"),),
          (TARGET, REPLAY), (("scene_lighting", "reads the scene color texture"),),
          "Scene color 0x0C210000 and per-view light sample positions.",
          "8×8 visibility buffer at 0x00C52C80 (solo 191 op651).",
          "The sample target is refreshed after the flare and shaft composites in observed solo frames.",
          PPU_RENDER, aliases=("flare visibility", "unknown_auxiliary", "unknown auxiliary"),
          checks=(("rt", ("0x00C52C80",)), ("fp", ("0x00A50A01",)), ("t0", ("0x0C210000",)))),
    Stage("snow", "Optional depth-aware snow overlay",
          (("0043D2E8", "Snow_IsEnabledAndReady"), ("0043D738", "Snow_DrawOverlay")),
          (DEPTH, SCISSOR, REPLAY), (("exposure_resolve", "post-chain source"), ("scene_depth", "snow sample depth"),
                                   ("light_shafts_flares", "earlier effects when enabled")),
          "The game scene depth descriptor, active view and snow state.",
          "Snow overlay into the current post chain.",
          "Guest enable and ready predicate. Presence has not been asserted for these two manifests.", MATERIALS),
    Stage("bloom", "Bloom prefilter, downsample and separable blur",
          (("00433B70", "Bloom and grade"), ("00432D38", "Bloom/grade enable predicate")),
          (TARGET, REPLAY), (("exposure_resolve", "post color input"), ("snow", "earlier overlay when enabled")),
          "Exposure-resolved color at 0x0E010000.",
          "640×360 → 320×180 → 160×90 ping-pong. Blur X and Y have the same instruction hash in the saved captures.",
          "Guest bloom/grade enable and initialization gates this chain. Match blur direction by FP address and texture binding.",
          INVENTORY.as_posix(), (13,), aliases=("blurx", "blury", "preblur"),
          checks=(("fp", ("0x00A4E501", "0x00A4E481", "0x00A4E601", "0x00A4E781")),)),
    Stage("grade_composite", "Bloom/color-grade composite",
          (("00433B70", "ColorGrade composite"), ("004331C0", "Safe-area border")),
          (TARGET, SCISSOR, REPLAY), (("exposure_resolve", "scene color"), ("bloom", "blur texture when enabled")),
          "Exposure-resolved scene and bloom chain.",
          "Composite into 0x0B300000 in both captures.",
          "Guest can select grading variants or missile-camera branch. A safe-area border is generated separately.",
          INVENTORY.as_posix(), (12, 14), aliases=("color grade", "colour grade", "grade"),
          checks=(("rt", ("0x0B300000",)), ("fp", ("0x00A4E901",)))),
    Stage("distance_blur", "Optional depth of field / distance blur",
          (("004390A0", "DepthPost_IsEnabledAndInitialized"), ("00439308", "DepthPost_DrawViewportPass")),
          (DEPTH, TARGET, REPLAY), (("grade_composite", "preceding post-chain content when applied"),
                                   ("scene_depth", "depth descriptor")),
          "Current post color, per-view depth and setup parameters.",
          "Distance-blurred color using FP 0x21 in the guest built-in shader table.",
          "Guest enable and initialized predicate. Presence has not been asserted for these two manifests.",
          MATERIALS, aliases=("depth of field", "distanceblur")),
    Stage("motion_blur", "Depth-aware motion blur and late post copy",
          (("0043B9D8", "MotionBlur draw"), ("0043B6C0", "Any view enabled"),
           ("0041C818", "RenderTexture textured rectangle")),
          (DEPTH, TARGET, REPLAY),
          (("grade_composite", "current post color when applied"), ("scene_depth", "reprojection depth"),
           ("distance_blur", "earlier depth effect when enabled")),
          "View-dependent transforms, scene depth 0x0D110000 and graded color.",
          "Blur into 0x0E010000 where enabled. A late textured copy can return the result to 0x0B300000.",
          "Per-view flags/mode determine motion blur or a copy branch.",
          INVENTORY.as_posix(), (15, 16), aliases=("motion blur", "depth reprojection"),
          checks=(("rt", ("0x0E010000",)), ("fp", ("0x00A4F681",)), ("t0", ("0x0D110000",)))),
    Stage("hud", "HUD, minimap, text and split-safe overlays",
          (("0014B398", "GameApp::updateGame"), ("0015C5B0", "TerritoriesMap"),
           ("00412048", "Prim rectangles"), ("004057D0", "Font glyphs"), ("002B9718", "Aim HUD viewport")),
          (SCISSOR, REPLAY), (("viewports", "view-specific HUD bounds"), ("grade_composite", "late color target when applicable"),
                            ("motion_blur", "late copy when applied")),
          "UI render lists, solid colors, glyph materials and per-view viewport state.",
          "Late meshes/quads, minimap and glyph batches. Font and primdash matches are representative signatures.",
          "Full-screen and per-view UI use different bounds. Individual material-to-widget identities remain incomplete.",
          INVENTORY.as_posix(), (17, 18, 19, 20), aliases=("interface", "hud split", "font"),
          checks=(("rt", ("0x0B300000", "0x00000000")), ("fp", ("0x00A50201", "0x00A4D701")))),
    Stage("display_correction", "Final guest gamma / deinterlace draw",
          (("00437578", "ColorGrade::DrawDisplayCorrection"),),
          ((D3D, "render_frame_body / backbuffer draw", 9562), REPLAY),
          (("hud", "late color when drawn"), ("grade_composite", "composited scene color when applied")),
          "Final scene/UI color. Both saved frames sample 0x0B300000.",
          "RSX scanout destination (rt=0 in these D3D12 capture records).",
          "FP gamma or deinterlace according to guest display path. The manifests prove the gamma variant here.",
          INVENTORY.as_posix(), (21,), aliases=("final gamma", "final blit", "deinterlace", "scanout"),
          checks=(("rt", ("0x00000000",)), ("fp", ("0x00A4F301",)), ("t0", ("0x0B300000",)))),
    Stage("present", "Guest flip, D3D12 replay and host Present",
          (("00408DF0", "swap_buffers"), ("004A12D0", "Wait for pending guest jobs")),
          ((GCM, "gcm_flip_request", 3623), (D3D, "d3d12_present", 10064), REPLAY,
           (D3D, "DXGI Present call", 9982), (D3D, "scanout_auto_present fallback", 8131)),
          (("fifo", "pending guest draws reach backend records"), ("display_correction", "normal gameplay display draw")),
          "Guest display buffer ID, queued draws and flip state.",
          "ExecuteCommandLists, backbuffer PRESENT transition and Windows DXGI Present.",
          "Warhawk uses direct cellGcmSetFlipCommand. D3D12 scanout and CPU framebuffer fallback are conditional toolkit paths. "
          "The saved manifests show guest draw-to-backbuffer, while the run logs identify the active D3D12 adapter.",
          SPINE, aliases=("dxgi", "swap", "flip", "presentation")),
)


SAVED = {
    "rsxcap-185": {"run": 185, "build": "candidate-3b", "view": "split, P1 spawn map and P2 beneath bridge",
                   "sha256": "df834637da70bd3c4cf2b4281f444d73d8cd22b82716978808aa0eb60d15964b"},
    "rsxcap-191": {"run": 191, "build": "candidate-4 7F8D1597", "view": "solo P1 on foot at the helipad",
                   "sha256": "a02c6bc7c4e53d5e7f2cb16a36d0fe56eb0b92679abf539f51fb58899287056b"},
}
BACKENDS = (
    {"id": "d3d12", "platform": "Windows", "active_in_saved_runs": True, "device": "RTX 5090",
     "scope": "Warhawk native execution in saved runs 185/191. Candidate-9 code locations are a separate static reference."},
    {"id": "vulkan", "platform": "Linux", "active_in_saved_runs": False,
     "scope": "Optional upstream toolkit backend. The RPCS3 Vulkan reference is an emulator run."},
    {"id": "metal", "platform": "macOS", "active_in_saved_runs": False,
     "scope": "Upstream toolkit backend without Warhawk runtime evidence in these samples."},
    {"id": "null", "platform": "headless", "active_in_saved_runs": False,
     "scope": "Toolkit diagnostic/software backend. Outside this native render evidence."},
)
REFERENCES = {
    "upstream_backends": "https://github.com/sp00nznet/ps3recomp/blob/master/docs/BUILDING.md",
    "upstream_rsx": "https://github.com/sp00nznet/ps3recomp/blob/master/docs/RSX_GRAPHICS.md",
    "rpcs3_rsx": "https://archive.fosdem.org/2022/schedule/event/ps3/attachments/slides/5257/export/events/attachments/ps3/slides/5257/slides.pdf",
}

DRAW = re.compile(r"^op(\d+)\s+DRAW\s+(.*)")
SCISSOR_LINE = re.compile(r"\bscissor: guest x=(-?\d+) y=(-?\d+) w=(\d+) h=(\d+)")
HEADER = re.compile(r"^frame_count=(\d+) draws=(\d+) backbuffer=(\d+x\d+)")
FIELDS = frozenset(("rt", "zeta", "fp", "fph", "t0", "t1", "t2", "t3", "vp", "cmask"))


def inspect_capture(manifest, *, stage_ids=None, sample_limit=2):
    """Read a saved manifest once and extract bounded metadata, without opening images."""
    if type(sample_limit) is not int or not 1 <= sample_limit <= 20:
        raise ValueError("sample limit must be an integer between 1 and 20")
    path = Path(manifest)
    result = {"manifest": str(path), "status": "missing", "frame": None, "recorded_draws": None,
              "backbuffer": None, "sha256": None, "parsed_draw_lines": 0, "clear_lines": 0,
              "other_op_lines": 0, "unclassified_draw_lines": 0, "matches": {}}
    if not path.is_file():
        return result
    config = [stage for stage in STAGES if stage.checks]
    selected = set(stage_ids) if stage_ids is not None else {stage.id for stage in STAGES}
    digest = hashlib.sha256()
    current = None

    def record(draw):
        draw_matches = [stage.id for stage in config
                        if all(draw.get(field) in values for field, values in stage.checks)]
        result["parsed_draw_lines"] += 1
        result["unclassified_draw_lines"] += not draw_matches
        for stage_id in draw_matches:
            if stage_id not in selected:
                continue
            bucket = result["matches"].setdefault(stage_id, {"count": 0, "scissors": [], "samples": []})
            bucket["count"] += 1
            scissor = draw.get("scissor")
            if scissor and scissor not in bucket["scissors"] and len(bucket["scissors"]) < 16:
                bucket["scissors"].append(scissor)
            if len(bucket["samples"]) < sample_limit:
                bucket["samples"].append(draw)

    with path.open("rb") as stream:
        for raw in stream:
            digest.update(raw)
            line = raw.decode("utf-8", errors="replace")
            if line.startswith("op"):
                if current is not None:
                    record(current)
                    current = None
                if match := DRAW.match(line):
                    current = {"op": int(match[1])}
                    for item in match[2].split():
                        key, sep, value = item.partition("=")
                        if sep and key in FIELDS:
                            current[key] = "0x" + value[2:].upper() if value.lower().startswith("0x") else value
                elif re.match(r"^op\d+\s+CLEAR\b", line):
                    result["clear_lines"] += 1
                elif re.match(r"^op\d+\s+\S+", line):
                    result["other_op_lines"] += 1
            elif current is not None and "scissor:" in line:
                if match := SCISSOR_LINE.search(line):
                    current["scissor"] = [int(value) for value in match.groups()]
            elif line.startswith("frame_count=") and (match := HEADER.match(line)):
                result.update(frame=int(match[1]), recorded_draws=int(match[2]), backbuffer=match[3])
    if current is not None:
        record(current)
    result["sha256"] = digest.hexdigest()
    result["status"] = "available" if result["frame"] is not None else "invalid"
    return result


def _normalized(value):
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _stage_rank(stage, term, numeric):
    keys = (stage.id, stage.title, *stage.aliases)
    if numeric:
        addresses = [f"0x{pc}" for pc, _ in stage.guest]
        addresses.extend(alias for alias in stage.aliases if re.fullmatch(r"0x[0-9a-f]+", alias, re.I))
        signatures = [value for _, values in stage.checks for value in values if value.startswith("0x")]
        if any(int(value, 16) == int(term, 16) for value in addresses + signatures):
            return 0
        return None
    if term in map(_normalized, (stage.id, *stage.aliases)):
        return 0
    words = set(term.split())
    if words and any(words <= set(_normalized(key).split()) for key in keys):
        return 1
    if words and words <= set(_normalized(" ".join((stage.inputs, stage.outputs, stage.condition))).split()):
        return 2
    return None


def _indexed_passes(root):
    table = root / INVENTORY
    if not table.is_file():
        return {}
    with table.open(encoding="utf-8-sig", newline="") as stream:
        return {int(row["order"]): row for row in csv.DictReader(stream, delimiter="\t")}


def _host_sources(backend_root):
    sources = {}
    for relative, expected in SOURCE_HASHES.items():
        path = backend_root / relative
        if path.is_file():
            sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
            sources[relative] = {"local_path": str(path), "sha256": sha256,
                                 "matches_reference": sha256 == expected, "reference_sha256": expected}
        else:
            sources[relative] = {"local_path": None, "sha256": None, "matches_reference": None,
                                 "reference_sha256": expected}
    return sources


def _describe(stage, root, host_sources, indexed_passes):
    guest = []
    for pc, symbol in stage.guest:
        path = root / DECOMP / f"0x{pc}.c"
        guest.append({"pc": f"0x{pc}", "symbol": symbol, "local_path": str(path) if path.is_file() else None})
    host = []
    for relative, symbol, line in stage.host:
        source = host_sources[relative]
        host.append({"path": relative, "symbol": symbol, "local_path": source["local_path"],
                     "line": line if source["matches_reference"] else None})
    return {
        "id": stage.id, "title": stage.title, "guest": guest, "host": host,
        "depends_on": [{"stage": id_, "condition": condition} for id_, condition in stage.depends_on],
        "inputs": stage.inputs, "outputs": stage.outputs, "condition": stage.condition, "evidence": stage.evidence,
        "static_inventory_rows": [{"order": order, "available": order in indexed_passes,
                                   "refined_by_stage_evidence": order in REFINED_PASS_ROWS,
                                   "name": indexed_passes.get(order, {}).get("pass_as_captured"),
                                   "evidence": indexed_passes.get(order, {}).get("evidence")}
                                  for order in stage.inventory_rows],
        "capture_signature": {field: list(values) for field, values in stage.checks},
    }


def pipeline(term=None, *, root=DEFAULT_ROOT, backend_root=BACKEND_ROOT, capture_root=CAPTURE_ROOT,
             include_samples=False, sample_limit=2, manifest=None):
    """Return the full render map or stages matching a name, address, or signature."""
    root, backend_root = Path(root).resolve(), Path(backend_root).resolve()
    indexed_passes = _indexed_passes(root)
    host_sources = _host_sources(backend_root)
    stages = list(STAGES)
    if term is not None:
        query = term.strip()
        numeric = bool(re.fullmatch(r"0x[0-9a-f]+", query, re.I))
        query = query if numeric else _normalized(query)
        ranked = [(rank, index, stage) for index, stage in enumerate(STAGES)
                  if (rank := _stage_rank(stage, query, numeric)) is not None]
        stages = [stage for _, _, stage in sorted(ranked)]
    result = {
        "schema_version": 1, "target": {"title_id": "BCES00008", "update": "01.50"},
        "query": term, "backends": list(BACKENDS), "host_reference": "candidate-9 toolkit tree bb25c96d",
        "host_sources": host_sources,
        "inventory": INVENTORY.as_posix(), "inventory_status": "available" if indexed_passes else "missing",
        "references": REFERENCES,
        "capture_scope": "Signature matches are partial and can overlap. A texture binding may be leftover state. "
                         "A draw without a matching rule is unclassified under this map.",
        "stages": [_describe(stage, root, host_sources, indexed_passes) for stage in stages],
    }
    if include_samples or manifest is not None:
        captures = []
        ids = [stage.id for stage in stages]
        if include_samples:
            for name, saved in SAVED.items():
                capture = inspect_capture(Path(capture_root) / name / "frame_00" / "manifest.txt",
                                          stage_ids=ids, sample_limit=sample_limit)
                captures.append({"id": name, "run": saved["run"], "build": saved["build"], "view": saved["view"],
                                 "expected_sha256": saved["sha256"],
                                 "hash_matches": capture["sha256"] == saved["sha256"] if capture["sha256"] else None,
                                 **capture})
        if manifest is not None:
            captures.append(inspect_capture(manifest, stage_ids=ids, sample_limit=sample_limit))
        result["captures"] = captures
    return result


def add_arguments(parser):
    parser.add_argument("query", nargs="*", help="stage name, guest PC, render target, or shader address/hash")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="local project with renderer analysis")
    parser.add_argument("--backend-root", type=Path, default=BACKEND_ROOT, help="local toolkit source checkout")
    parser.add_argument("--capture-root", type=Path, default=CAPTURE_ROOT, help="parent of known saved captures")
    parser.add_argument("--samples", action="store_true", help="inspect both archived frame_00 capture manifests")
    parser.add_argument("--manifest", type=Path, help="inspect one extra saved capture manifest")
    parser.add_argument("--sample-limit", type=int, default=2, help="draw samples per matched stage and capture")


def run_query(args):
    return pipeline(" ".join(args.query) or None, root=args.root, backend_root=args.backend_root,
                    capture_root=args.capture_root, include_samples=args.samples, sample_limit=args.sample_limit,
                    manifest=args.manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    try:
        result = run_query(parser.parse_args(argv))
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
