import os, sys, unittest
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from rich_gang_os.voice.config import ConfigError, load_config

class TestConfig(unittest.TestCase):
    def test_missing_env_error_names_missing_var(self):
        with self.assertRaises(ConfigError) as cm:
            load_config(env={}, required=["LIVEKIT_URL"])
        self.assertIn("LIVEKIT_URL", str(cm.exception))
        self.assertIn("LIVEKIT_URL", cm.exception.missing)

    def test_missing_multiple_named(self):
        cfg = load_config(env={})
        with self.assertRaises(ConfigError) as cm:
            cfg.require("livekit_url", "livekit_api_key")
        msg = str(cm.exception)
        self.assertIn("LIVEKIT_URL", msg)
        self.assertIn("LIVEKIT_API_KEY", msg)

    def test_require_liveavatar_names_both(self):
        cfg = load_config(env={})
        with self.assertRaises(ConfigError) as cm:
            cfg.require_liveavatar()
        self.assertIn("LIVEAVATAR_API_KEY", str(cm.exception))
        self.assertIn("HEYGEN_LIVEAVATAR_ID", str(cm.exception))

    def test_no_default_secret(self):
        cfg = load_config(env={})
        self.assertIsNone(cfg.livekit_api_key)
        self.assertIsNone(cfg.livekit_api_secret)
        self.assertIsNone(cfg.deepgram_api_key)
        self.assertIsNone(cfg.liveavatar_api_key)

    def test_env_values_are_read(self):
        cfg = load_config(env={"LIVEKIT_URL": "wss://example.invalid", "TTS_PROVIDER": "elevenlabs", "STT_MODEL": "nova-3"})
        self.assertEqual(cfg.livekit_url, "wss://example.invalid")
        self.assertEqual(cfg.tts_provider, "elevenlabs")
        self.assertEqual(cfg.stt_model, "nova-3")

    def test_invalid_tts_provider_rejected(self):
        with self.assertRaises(ConfigError):
            load_config(env={"TTS_PROVIDER": "bogus"})

if __name__ == "__main__":
    unittest.main()
