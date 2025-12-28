import os
import unittest
from unittest import mock

from app.llm.providers import ProviderError
from app.llm.providers.gemini import _convert_messages
from app.pal import agent
from app.pal.guardrails import enforce_live_data_mode, is_live_data_request


class TestGeminiConversion(unittest.TestCase):
    def test_message_conversion(self):
        messages = [
            {"role": "system", "content": "System prompt"},
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there"},
        ]
        system, contents = _convert_messages(messages)
        self.assertEqual(system, "System prompt")
        self.assertEqual(contents[0]["role"], "user")
        self.assertEqual(contents[0]["parts"][0]["text"], "Hello")
        self.assertEqual(contents[1]["role"], "model")
        self.assertEqual(contents[1]["parts"][0]["text"], "Hi there")


class TestPalRouting(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.copy()
        os.environ.update(
            {
                "PAL_ROUTE_FOR_CHAT": "smart",
                "CHAT_DEFAULT_PROVIDER": "perplexity",
                "CHAT_DEFAULT_MODEL": "sonar",
                "CHAT_SECONDARY_PROVIDER": "gemini",
                "CHAT_SECONDARY_MODEL": "gemini-3-flash-preview",
                "CHAT_LIVE_DATA_MODE": "require_retrieval",
            }
        )

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    @mock.patch("app.pal.agent.router.chat")
    def test_routes_live_data_to_perplexity(self, mock_chat):
        mock_chat.return_value = "ok"
        messages = [{"role": "user", "content": "NVDA price now"}]
        agent.pal_ai_guru_chat(messages)
        args, _ = mock_chat.call_args
        self.assertEqual(args[1], "perplexity")

    @mock.patch("app.pal.agent.router.chat")
    def test_routes_reasoning_to_gemini(self, mock_chat):
        mock_chat.return_value = "ok"
        messages = [{"role": "user", "content": "Help me plan my workouts"}]
        agent.pal_ai_guru_chat(messages)
        args, _ = mock_chat.call_args
        self.assertEqual(args[1], "gemini")

    @mock.patch("app.pal.agent.router.chat")
    def test_fallback_on_provider_error(self, mock_chat):
        mock_chat.side_effect = [ProviderError("fail"), "ok"]
        messages = [{"role": "user", "content": "Help me plan my workouts"}]
        reply = agent.pal_ai_guru_chat(messages)
        self.assertEqual(reply, "ok")


class TestLiveDataGuardrail(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.copy()
        os.environ["CHAT_LIVE_DATA_MODE"] = "require_retrieval"

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def test_guardrail_detects_live_data(self):
        self.assertTrue(is_live_data_request("What is the latest SPY price?"))

    def test_guardrail_overrides_provider(self):
        override, refusal = enforce_live_data_mode("price now", "gemini", "perplexity")
        self.assertEqual(override, "perplexity")
        self.assertIsNone(refusal)

    def test_guardrail_refuses_without_retrieval(self):
        override, refusal = enforce_live_data_mode("price now", "gemini", None)
        self.assertIsNone(override)
        self.assertTrue(refusal)


if __name__ == "__main__":
    unittest.main()
