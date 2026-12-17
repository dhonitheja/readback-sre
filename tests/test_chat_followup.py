import unittest
from unittest.mock import patch
from chat_router import classify, fallback

class FollowupTests(unittest.TestCase):
    def test_followup_preserves_intent_without_model(self):
        with patch("chat_router.http.client.HTTPConnection") as conn:
            for intent in ("checks","findings","summary","root_cause"):
                self.assertEqual(classify("Can you explain that further?",intent),
                                 {"intent":intent,"mode":"context_followup"})
            conn.assert_not_called()

    def test_no_context(self):
        self.assertEqual(classify("Tell me more")["intent"],"help")

    def test_recommendation_fallback(self):
        self.assertEqual(fallback("What should I investigate first?"),"checks")
