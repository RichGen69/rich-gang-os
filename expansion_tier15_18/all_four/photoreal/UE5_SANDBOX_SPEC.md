# Choice 1 — Photoreal Sandbox: scaffold + contract, not a stream

Status: **SPEC + CONTRACT ONLY. No UE5 build, no GPU node, no
stream, no artist hired.**

## What already exists (do not duplicate it)

- UE5 scaffold at `~/workspace/rich_gang_room_ue5/`:
  `RichGangRoom.uproject` (target UE 5.4, PixelStreaming enabled),
  `Config/DefaultEngine.ini` (starting render values, unmeasured),
  `README.md`, `ROOM_SCENE_SPEC.md` (boardroom for the 10
  configured; midway gallery for the 32 registry-only by universe;
  Twilight Zone door that never opens by design).
- Flutter client contract `flutter_app/lib/core/pixel_stream_client.dart`
  whose only implementation, `UnavailablePixelStreamClient`,
  reports UNAVAILABLE with the reason attached (3/3 tests).
- Verified environment fact: no UE5 editor and no GPU exist in
  this VM. Nothing here changes that.

## What this intake adds

- `stream_contract.md` in this folder: the signalling / stream
  state contract a real UE5 + Pixel Streaming host would have to
  satisfy before any Flutter client stops reporting UNAVAILABLE.
  States are UNAVAILABLE → CONNECTING → STREAMING → FAILED, with
  an explicit reason on failure and no fake frames at any point.
- This spec as the cost/decision record. Paste figures
  (4K60, Lumen, sub-100ms, AWS g5.2xlarge ~$0.50–$1.00/GPU-hr,
  ~$360–$720/mo for one dedicated node) are estimates and targets,
  not quotes or measurements. A 24/7 dedicated node is a recurring
  bill, not a one-time build step.

## Gates before a real stream exists

1. GPU host + signalling server — Richard's provider and budget
   decision (not authorised by chat alone; a recurring cloud bill).
2. UE5 artist to rig MetaHumans and map animations — not hired.
3. A real editor build + live pass (render values measured, not
   starting values) + LiveKit/Deepgram keys for voice.
4. Roster resolution: the paste's Flutter screen crew (Chosen,
   Kiko, Willow, Kai, Reaper) does not match the app's Danny-led
   42-entry registry. The stream's cast list must be resolved by
   Richard before any avatar is rigged — do not rig a crew that
   may be renamed.
