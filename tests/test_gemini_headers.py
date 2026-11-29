import pytest
from unittest.mock import patch, MagicMock
import asyncio
import aiohttp

def test_source_analyzer_gemini_key_in_header_not_url():
    """Verify source_analyzer sends key in x-goog-api-key header and not ?key= query."""
    from truth_mirror.source_analyzer import _call_gemini_async
    
    with patch("aiohttp.ClientSession.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.json = MagicMock()
        async def _mock_json(): return {"candidates": [{"content": {"parts": [{"text": "{\"stance\": \"SUPPORTED\"}"}]}}]}
        mock_resp.json.side_effect = _mock_json
        
        # Async context manager mock
        mock_post.return_value.__aenter__.return_value = mock_resp
        
        with patch("truth_mirror.key_rotator.get_current_key", return_value="AIzaSyTEST_KEY_SOURCE"):
            async def _run():
                async with aiohttp.ClientSession() as session:
                    return await _call_gemini_async(prompt="test prompt", model="gemini-2.5-flash", session=session)
            asyncio.run(_run())
                
        assert mock_post.called, "mock_post was not called"
        called_url = mock_post.call_args[0][0]
        called_headers = mock_post.call_args[1].get("headers", {})
        assert "?key=" not in called_url, f"Gemini API key leaked in URL query: {called_url}"
        assert called_headers.get("x-goog-api-key") == "AIzaSyTEST_KEY_SOURCE", f"Missing x-goog-api-key header: {called_headers}"

def test_keyword_extractor_gemini_key_in_header_not_url():
    from truth_mirror.keyword_extractor import extract_search_queries
    with patch("aiohttp.ClientSession.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status = 200
        mock_resp.json = MagicMock()
        async def _mock_json(): return {"queries": ["q1", "q2", "q3"]}
        mock_resp.json.side_effect = _mock_json
        mock_post.return_value.__aenter__.return_value = mock_resp
        
        with patch("truth_mirror.keyword_extractor.get_current_key", return_value="AIzaSyTEST_KEY_KW"):
            asyncio.run(extract_search_queries("some claim"))
            
        assert mock_post.called
        called_url = mock_post.call_args[0][0]
        called_headers = mock_post.call_args[1].get("headers", {})
        assert "?key=" not in called_url, f"Gemini API key leaked in URL query: {called_url}"
        assert called_headers.get("x-goog-api-key") == "AIzaSyTEST_KEY_KW"


def test_stance_analyzer_gemini_key_in_header_not_url():
    """Verify stance analyzer sends key in x-goog-api-key header and not ?key= query."""
    from truth_mirror.stance import StanceAnalyzer
    from truth_mirror.models import EvidenceItem
    analyzer = StanceAnalyzer()
    item = EvidenceItem(
        source_title="The sky is blue",
        source_type="journalism",
        publisher="Reuters",
        date="2026-01-01",
        url_or_id="https://example.com/sky",
        excerpt="The sky is blue and sunny in the daytime. High confidence observations confirmed.",
        perspective_label="western",
    )
    with patch("requests.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "{\"stance\": \"supports\"}"}]}}]
        }
        mock_post.return_value = mock_resp

        with patch("truth_mirror.stance.get_current_key", return_value="AIzaSyTEST_KEY_STANCE"):
            analyzer.detect("The sky is blue and sunny", item)

        assert mock_post.called
        called_url = mock_post.call_args[0][0]
        called_headers = mock_post.call_args[1].get("headers", {})
        assert "?key=" not in called_url, f"Gemini API key leaked in URL query: {called_url}"
        assert called_headers.get("x-goog-api-key") == "AIzaSyTEST_KEY_STANCE"


def test_embeddings_gemini_key_in_header_not_url():
    """Verify embeddings module sends key in x-goog-api-key header and not ?key= query."""
    from truth_mirror.embeddings import get_gemini_embedding
    with patch("requests.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"embedding": {"values": [0.1, 0.2, 0.3]}}
        mock_post.return_value = mock_resp

        with patch("truth_mirror.embeddings.get_current_key", return_value="AIzaSyTEST_KEY_EMB"):
            emb = get_gemini_embedding("test text")

        assert mock_post.called
        assert emb == [0.1, 0.2, 0.3]
        called_url = mock_post.call_args[0][0]
        called_headers = mock_post.call_args[1].get("headers", {})
        assert "?key=" not in called_url, f"Gemini API key leaked in URL query: {called_url}"
        assert called_headers.get("x-goog-api-key") == "AIzaSyTEST_KEY_EMB"


def test_llm_fallback_gemini_key_in_header_not_url():
    """Verify LLMFallbackChain sends key in x-goog-api-key header and not ?key= query."""
    from truth_mirror.llm_fallback import LLMFallbackChain
    chain = LLMFallbackChain(
        sequence=["gemini"],
        models={"gemini": "gemini-2.5-flash"},
        tracker_module="test_mod",
    )
    with patch("requests.post") as mock_post:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "{\"key\": \"value\"}"}]}}]
        }
        mock_post.return_value = mock_resp

        with patch("truth_mirror.llm_fallback.get_current_key", return_value="AIzaSyTEST_KEY_FALLBACK"):
            result = chain._call_gemini("test prompt")

        assert mock_post.called
        assert result == {"key": "value"}
        called_url = mock_post.call_args[0][0]
        called_headers = mock_post.call_args[1].get("headers", {})
        assert "?key=" not in called_url, f"Gemini API key leaked in URL query: {called_url}"
        assert called_headers.get("x-goog-api-key") == "AIzaSyTEST_KEY_FALLBACK"

