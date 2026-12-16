"""Edge posture checker — stdlib only, no network, no model.

Reports facts about the local environment; it does not run
inference and does not claim any hardware can run any model.
"""

import os

CLOUD_KEY_VARS = (
    "ANTHROPIC_API_KEY",
    "OPENAI_API_KEY",
    "GOOGLE_API_KEY",
    "NVIDIA_API_KEY",
    "MOONSHOT_API_KEY",
    "LIVEKIT_API_KEY",
    "DEEPGRAM_API_KEY",
)


def edge_posture(env=None):
    env = env if env is not None else os.environ
    present = [v for v in CLOUD_KEY_VARS if env.get(v)]
    return {
        "mode": "sovereign_edge_local_only",
        "single_conversation_store": "rust_rusqlite",
        "room_fts5": "parked_unwired",
        "on_device_inference": "LiteRT-LM_spike_only_after_APK_device_verified",
        "model_downloaded": False,
        "hardware_purchased": False,
        "cloud_keys_present_in_env": present,
        "cloud_free_control_plane": len(present) == 0,
    }
