# Pixel stream contract (UE5 + WebRTC, for a future host)

- Client states: UNAVAILABLE, CONNECTING, STREAMING, FAILED.
- UNAVAILABLE is the only honest state today: no GPU host, no
  signalling server, no stream. Reason must be attached.
- CONNECTING requires, all at once: a signalling URL (placeholder
  only here — no real URL exists), a room identity, and a
  LiveKit/voice decision. Missing any one = stay UNAVAILABLE.
- STREAMING requires a live WebRTC frame source. A static image,
  a Three.js canvas, or a scripted animation is NOT a stream and
  must never be labelled as one.
- FAILED requires a reason (host down, signalling refused,
  codec mismatch, auth denied) and must not retry silently in a
  loop that could bill GPU hours.
- Cost guard: a 24/7 GPU node bills whether anyone watches or
  not. Any host must have an explicit start/stop control owned
  by Richard (human approval), not an always-on default.
