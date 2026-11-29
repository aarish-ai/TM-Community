"""Tests for Strict Enum Allowlists & HTML Escaping on LLM Outputs (Task 15, H-10, L-09)."""

import unittest
from unittest.mock import MagicMock, patch
import asyncio


class TestLLMOutputValidation(unittest.TestCase):
    def test_validate_verdict(self):
        from truth_mirror.security import validate_verdict

        valid_list = [
            "Supported", "Partially supported", "Partially Supported", "Contradicted",
            "Unsupported", "Unclear", "Out of Scope", "Misleading", "Media Blackout",
            "SUPPORTED", "PARTIALLY_SUPPORTED", "UNVERIFIABLE", "MEDIA BLACKOUT"
        ]
        for v in valid_list:
            self.assertEqual(validate_verdict(v), v)
            # Case insensitive check
            self.assertEqual(validate_verdict(v.lower()).lower(), v.lower())

        # Malicious strings and unexpected inputs must fall back to default
        malicious = [
            "<script>alert(1)</script>",
            "SYSTEM_PROMPT_OVERRIDE",
            "SELECT * FROM users",
            "TRUE; DROP TABLE verdicts; --",
            "UNKNOWN_RANDOM_STATUS",
            "",
            None
        ]
        for bad in malicious:
            self.assertEqual(validate_verdict(bad), "Unclear")
            self.assertEqual(validate_verdict(bad, default="UNVERIFIABLE"), "UNVERIFIABLE")

    def test_escape_html_entities(self):
        from truth_mirror.security import escape_html_entities

        raw = "<img src=x onerror=alert(1)>"
        escaped = escape_html_entities(raw)
        self.assertNotIn("<img", escaped)
        self.assertIn("&lt;img", escaped)
        self.assertIn("&gt;", escaped)

        mixed = 'Breaking: "News" & <script>alert("XSS")</script>'
        escaped_mixed = escape_html_entities(mixed)
        self.assertNotIn("<script>", escaped_mixed)
        self.assertIn("&lt;script&gt;", escaped_mixed)
        self.assertIn("&amp;", escaped_mixed)
        self.assertIn("&quot;", escaped_mixed)

        # Edge cases
        self.assertEqual(escape_html_entities(""), "")
        self.assertEqual(escape_html_entities(None), "")
        self.assertEqual(escape_html_entities("Clean text 123"), "Clean text 123")

    def test_verdict_engine_output_validation(self):
        from truth_mirror.verdict_engine import VerdictEngine

        engine = VerdictEngine()
        malicious_response = """{
            "verdict": "<script>alert('pwned')</script>",
            "confidence": 0.9,
            "one_line_verdict": "<script>alert(1)</script>",
            "full_reasoning": "Reasoning with <b>bold</b> and <img src=x onerror=alert(2)>",
            "what_is_true": "True <script>",
            "what_is_false": "False <script>",
            "what_is_unclear": "Unclear <script>",
            "strongest_evidence_for": "Evidence <for>",
            "strongest_evidence_against": "Evidence <against>",
            "source_quality_note": "Quality <note>"
        }"""

        with patch.object(engine, "_call_gemini_sync_sdk", return_value=malicious_response):
            verdict = asyncio.run(engine.generate(
                source_analyses=[],
                hidden_stories=[],
                claim="Test claim",
                gemini_client=None
            ))

        # Verdict should fall back to default allowlist verdict UNVERIFIABLE
        self.assertEqual(verdict.verdict, "UNVERIFIABLE")

        # Free text fields must be HTML-escaped
        self.assertNotIn("<script>", verdict.one_line_verdict)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", verdict.one_line_verdict)

        self.assertNotIn("<b>", verdict.full_reasoning)
        self.assertNotIn("<img", verdict.full_reasoning)
        self.assertIn("&lt;b&gt;bold&lt;/b&gt;", verdict.full_reasoning)
        self.assertIn("&lt;img", verdict.full_reasoning)

        self.assertNotIn("<script>", verdict.what_is_true)
        self.assertIn("&lt;script&gt;", verdict.what_is_true)
        self.assertIn("&lt;script&gt;", verdict.what_is_false)
        self.assertIn("&lt;script&gt;", verdict.what_is_unclear)
        self.assertIn("&lt;for&gt;", verdict.strongest_evidence_for)
        self.assertIn("&lt;against&gt;", verdict.strongest_evidence_against)
        self.assertIn("&lt;note&gt;", verdict.source_quality_note)

    def test_geo_synthesizer_output_validation(self):
        try:
            from truth_mirror.geo_synthesizer import GeopoliticalSynthesizer
        except ImportError:
            from truth_mirror.geo_synthesizer import GeoSynthesizer as GeopoliticalSynthesizer

        mock_client = MagicMock()
        mock_response = MagicMock()
        mock_response.text = """{
            "verdict": "<script>alert('pwn')</script>",
            "confidence": 0.8,
            "verdict_reasoning": "Reasoning <script>alert(1)</script>",
            "source_agreement_level": "moderate",
            "story": {
                "headline": "Headline <script>alert(2)</script>",
                "background": "Background <img src=x onerror=alert(3)>",
                "current_situation": "Situation <b>bold</b>",
                "key_actors": [],
                "timeline_hints": [],
                "sources_agreeing_on": "Agreement <tag>"
            },
            "has_dispute": false,
            "key_sources": [],
            "missing_evidence": []
        }"""
        mock_client.models.generate_content.return_value = mock_response

        with patch("truth_mirror.geo_synthesizer.genai.Client", return_value=mock_client), \
             patch("truth_mirror.key_rotator.get_current_key", return_value="fake_key"), \
             patch("truth_mirror.geo_synthesizer.GENAI_AVAILABLE", True):
            synthesizer = GeopoliticalSynthesizer(client=mock_client)
            result = synthesizer.synthesize("Claim", "subtype", "parties", "evidence")

        # Verdict should be validated to Unclear
        self.assertEqual(result.verdict, "Unclear")

        # Free text fields must be HTML-escaped
        self.assertNotIn("<script>", result.verdict_reasoning)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", result.verdict_reasoning)

        self.assertIsNotNone(result.story)
        self.assertNotIn("<script>", result.story.headline)
        self.assertIn("&lt;script&gt;alert(2)&lt;/script&gt;", result.story.headline)

        self.assertNotIn("<img", result.story.background)
        self.assertIn("&lt;img", result.story.background)

        self.assertNotIn("<b>", result.story.current_situation)
        self.assertIn("&lt;b&gt;bold&lt;/b&gt;", result.story.current_situation)
        self.assertIn("&lt;tag&gt;", result.story.sources_agreeing_on)

    def test_enable_react_agent_and_tool_guard(self):
        from truth_mirror.constants import ENABLE_REACT_AGENT
        self.assertFalse(ENABLE_REACT_AGENT)

        from truth_mirror.agent import ReActAgent
        mock_llm = MagicMock()
        mock_llm.complete.side_effect = [
            "Thought: test\nAction: malicious_tool\nAction Input: foo\n",
            "Final Answer: done"
        ]
        tools = {"safe_tool": lambda x: "safe"}
        agent = ReActAgent(mock_llm, tools, max_iterations=2)
        answer = agent.run("test question")
        self.assertEqual(answer, "done")
        # Ensure the prompt observation clearly recorded that malicious_tool was rejected
        call_prompts = [call.args[0] for call in mock_llm.complete.call_args_list]
        self.assertTrue(any("not a valid tool" in p for p in call_prompts))


if __name__ == "__main__":
    unittest.main()
