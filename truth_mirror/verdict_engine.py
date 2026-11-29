import os
import json
import logging
from dataclasses import dataclass
from typing import List
import asyncio

from truth_mirror.source_analyzer import SourceAnalysis
from truth_mirror.hidden_story_extractor import HiddenStory
from truth_mirror.run_tracker import tracker
from truth_mirror.model_config import OPENROUTER_VERDICT_FALLBACK
from truth_mirror.pipeline_status import set_stage
from truth_mirror.utils import parse_llm_json
from truth_mirror.security import validate_verdict, escape_html_entities
try:
    from google.genai import types
except ImportError:
    types = None

logger = logging.getLogger(__name__)

@dataclass
class IntelligenceVerdict:
    verdict: str
    confidence: float
    confidence_label: str
    
    one_line_verdict: str
    full_reasoning: str
    
    what_is_true: str
    what_is_false: str
    what_is_unclear: str
    
    strongest_evidence_for: str
    strongest_evidence_against: str
    
    source_quality_note: str

class VerdictEngine:
    def _call_gemini_sync_sdk(self, prompt: str = ""):
        from truth_mirror.key_rotator import get_current_key, rotate_gemini_key
        api_key = get_current_key()
        if not (api_key and types): return None
        from google import genai
        client = genai.Client(api_key=api_key, http_options={'timeout': 60000})
        response = client.models.generate_content(
            model="gemini-3.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.2,
            )
        )
        return response.text

    async def generate(
        self,
        source_analyses: List[SourceAnalysis],
        hidden_stories: List[HiddenStory],
        claim: str,
        gemini_client,
        temporal_context=None,
        request_id: str = None
    ) -> IntelligenceVerdict:
        set_stage("weighing_contradictions", request_id=request_id)
    
        support_count = sum(1 for s in source_analyses if s.stance == "SUPPORTS")
        contradict_count = sum(1 for s in source_analyses if s.stance == "CONTRADICTS")
        partial_count = sum(1 for s in source_analyses if s.stance == "PARTIALLY_SUPPORTS")
        inconclusive_count = sum(1 for s in source_analyses if s.stance in ["INCONCLUSIVE", "BACKGROUND_ONLY"])
        
        stance_parts = []
        for s in source_analyses:
            stance_parts.append(f"[{s.source_name}] ({s.alignment}) -> {s.stance} ({s.stance_confidence}): {s.stance_reasoning}")
        formatted_source_stances = "\n".join(stance_parts)
        
        hidden_story_titles = "\n".join([f"- {h.title}" for h in hidden_stories])
        
        temporal_section = ""
        if temporal_context and hasattr(temporal_context, 'date_qualifier') and temporal_context.date_qualifier:
            temporal_section = (
                f"\n⏰ TEMPORAL VERIFICATION BOUNDARY:\n"
                f"This claim MUST be evaluated strictly {temporal_context.date_qualifier}.\n"
                f"Temporal classification: {temporal_context.temporal_type.replace('_', ' ')}.\n"
                f"- If no sources confirm this claim is true {temporal_context.date_qualifier}, the verdict should reflect insufficient current evidence.\n"
                f"- Historical articles about similar past events do NOT constitute evidence for the current timeframe.\n"
                f"- Clearly state in your reasoning whether current, real-time evidence exists or if only historical references were found.\n"
            )

        prompt = f"""You are a senior fact-checker and intelligence analyst issuing a final verdict on a claim.

CLAIM: {claim}
{temporal_section}
EVIDENCE SUMMARY:
Total sources analyzed: {len(source_analyses)}
Supporting: {support_count} | Contradicting: {contradict_count} | Partially supporting: {partial_count} | Inconclusive: {inconclusive_count}

SOURCE STANCE BREAKDOWN:
{formatted_source_stances}

HIDDEN STORY TITLES & OMISSIONS:
{hidden_story_titles}

Based on all of the above, issue a final verdict in this JSON format:
{{
  "verdict": "SUPPORTED | PARTIALLY_SUPPORTED | CONTRADICTED | MISLEADING | UNVERIFIABLE | MEDIA BLACKOUT",
  "confidence": 0.0,
  "confidence_label": "HIGH | MODERATE | LOW",
  "one_line_verdict": "Single sentence plain English verdict.",
  "full_reasoning": "3-5 sentences explaining the verdict and what evidence drove it. EXPLICITLY incorporate any profound Hidden Stories or narrative omissions into your reasoning.",
  "what_is_true": "The verified parts of the claim.",
  "what_is_false": "The disproven parts of the claim.",
  "what_is_unclear": "What remains unconfirmed.",
  "strongest_evidence_for": "Best specific evidence supporting the claim.",
  "strongest_evidence_against": "Best specific evidence contradicting it.",
  "source_quality_note": "Assessment of source balance and potential gaps in the evidence package."
}}

Verdict definitions:
- SUPPORTED: Strong corroborated evidence confirms the claim across independent sources
- PARTIALLY_SUPPORTED: Core claim has some truth but key details are wrong, exaggerated, or missing. Use this verdict if the empirical evidence supports a claim but formal institutional consensus is lacking.
- CONTRADICTED: Multiple credible independent sources directly disprove the claim
- MISLEADING: Claim uses true facts in a way that creates a false overall impression
- UNVERIFIABLE: Insufficient credible independent evidence to confirm or deny. DO NOT use this if there is substantial empirical evidence; use PARTIALLY_SUPPORTED instead.
- MEDIA BLACKOUT: Widespread, coordinated silence or refusal to engage with the claim in a way that signals narrative control or suppression (e.g., all sources are 'INCONCLUSIVE' rather than 'CONTRADICTING').

CRITICAL REASONING RULES (ALWAYS APPLY):
1. DUAL-LAYER ANALYSIS: You MUST ALWAYS separate raw empirical evidence on the ground (Layer 1) from formal institutional, legal, or diplomatic labels (Layer 2). If ground reality strongly suggests the core of a claim is happening (e.g., massive civilian casualties, infrastructure destruction), strongly lean toward PARTIALLY_SUPPORTED (or SUPPORTED) even if the international community, courts, or media strictly avoid a specific label (like "genocide" or "war crime"). Do not require unanimous global legal agreement to recognize heavy empirical evidence.
2. SOVEREIGNTY & DISPUTES: When addressing contested entities (e.g., Taiwan), ground reality overrides diplomatic rhetoric. For example, regarding Taiwan, lean towards affirming its status based on the ground reality that it has its own borders, government, and elections. Present the opposing stance (e.g., "China claims it is part of its territory") as a diplomatic position, not an overriding fact that invalidates the ground reality.
3. Weight independent sources (wire services, OSINT, independent journalism) more heavily than state media.
4. State media on both sides corroborating = weaker signal than independent sources corroborating.
5. ABSENCE OF EVIDENCE FOR MAJOR EVENTS: For claims alleging massive, highly visible current events (e.g., a new war, a nuclear strike, the death of a world leader), a complete lack of contemporary evidence in major global and regional news sources MUST result in a CONTRADICTED verdict, not UNVERIFIABLE. The complete absence of reporting for an event that would universally generate massive coverage is proof that it is false.
6. CO-SYNTHESIZE EVIDENCE: When forming your verdict, you must actively integrate raw, ground-level Active News reports alongside encyclopedic sources (like Wikipedia). Treat WikiPedia as a Credible Source of Evidence, highlight a contradiction only if many sources directly go against what WikiPedia says, but also analyze News Sources to further investigate the claims.

- Return ONLY a valid JSON object. Do NOT wrap your response in ```json markdown code blocks. Do NOT include any strings, explanations, or preamble text. The first character of your response must be '{{' and the last must be '}}'. Any non-object element will cause a system failure.
"""
        async def run_async_inner():
            import os, time, re, random
            import aiohttp
            data = None
            gemini_client = None
            max_retries = 5
            
            for attempt in range(max_retries):
                try:
                    if attempt > 0:
                        await asyncio.sleep(2)
                        
                    raw_json = await asyncio.to_thread(self._call_gemini_sync_sdk, prompt)
                    if raw_json is not None:
                        data = parse_llm_json(raw_json)
                        if data is not None:
                            tracker.record("verdict_generation", "gemini-3.5-flash", "gemini", "success")
                        break
                except Exception as e:
                    logger.warning(f"Gemini verdict engine failed on attempt {attempt+1}: {e}")
                    if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                        logger.warning("Rotating Gemini key due to 429 in verdict_engine...")
                        tracker.record("verdict_generation", "gemini-3.5-flash", "gemini", "rate_limited")
                        from truth_mirror.key_rotator import rotate_gemini_key
                        rotate_gemini_key()
            
            if data is None:
                # TRY GROQ BEFORE OPENROUTER
                try:
                    from truth_mirror.groq_router import (
                        GROQ_ANALYSIS_PRIMARY,
                        GROQ_ANALYSIS_FALLBACK_1,
                        GROQ_ANALYSIS_FALLBACK_2,
                        GROQ_ANALYSIS_FALLBACK_3,
                        call_groq_with_model_fallback,
                    )

                    groq_payload_template = {
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.1,
                        "max_tokens": 2048,
                        "response_format": {"type": "json_object"},
                    }

                    groq_content, groq_status, model_used = await asyncio.to_thread(
                        call_groq_with_model_fallback,
                        models=[
                            GROQ_ANALYSIS_PRIMARY,
                            GROQ_ANALYSIS_FALLBACK_1,
                            GROQ_ANALYSIS_FALLBACK_2,
                            GROQ_ANALYSIS_FALLBACK_3,
                        ],
                        payload_template=groq_payload_template,
                        timeout=60,
                        log_prefix="[VerdictEngine]",
                    )
                    if groq_status == "success" and groq_content:
                        data = parse_llm_json(groq_content)
                        if data is not None:
                            logger.info("[VerdictEngine] Groq fallback succeeded.")
                            tracker.record(
                                "verdict_generation",
                                model_used or GROQ_ANALYSIS_PRIMARY,
                                "groq",
                                "fallback_used",
                            )
                        else:
                            logger.warning("[VerdictEngine] JSON parse failed.")
                except Exception as e:
                    logger.warning(f"[VerdictEngine] Groq fallback failed: {e}")
                    data = None

            if data is None:
                api_key = os.environ.get("OPENROUTER_API_KEY")
                if api_key and not api_key.startswith("your_"):
                    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
                    payload = {
                        "model": OPENROUTER_VERDICT_FALLBACK,
                        "messages": [{"role": "user", "content": prompt + "\n\nRespond ONLY with the exact JSON object. No other text."}]
                    }
                    
                    for attempt in range(4):
                        try:
                            async with aiohttp.ClientSession() as session:
                                async with session.post(
                                    "https://openrouter.ai/api/v1/chat/completions",
                                    headers=headers,
                                    json=payload,
                                    timeout=aiohttp.ClientTimeout(total=30)
                                ) as response:
                                    if response.status != 200:
                                        wait_time = (2 ** attempt) + random.uniform(0, 1)
                                        await asyncio.sleep(wait_time)
                                        continue
                                        
                                    resp_data = await response.json()
                                    raw_json = resp_data["choices"][0]["message"]["content"]
                                    data = parse_llm_json(raw_json)
                                    if data is not None:
                                        tracker.record("verdict_generation", OPENROUTER_VERDICT_FALLBACK, "openrouter", "fallback_used")
                                    break
                        except Exception as e:
                            wait_time = (2 ** attempt) + random.uniform(0, 1)
                            logger.warning(f"OpenRouter verdict generation failed on attempt {attempt+1}. Waiting {wait_time:.2f}s before retry. Error: {e}")
                            await asyncio.sleep(wait_time)
                            
            if data is None:
                tracker.record("verdict_generation", "ALL_FAILED", "none", "failed")
                logger.error("All API fallbacks failed for verdict generation.")
            return data

        try:
            set_stage("synthesizing_verdict", request_id=request_id)
            data = await run_async_inner()
            if data and not isinstance(data, dict):
                logger.warning(f"Verdict data is not a dict: {type(data)}")
                data = None
            if data:
                raw_confidence = float(data.get("confidence", 0.0))
                if raw_confidence > 0.85:
                    confidence_label = "Very High"
                elif raw_confidence > 0.50:
                    confidence_label = "High"
                elif raw_confidence > 0.30:
                    confidence_label = "Moderate"
                else:
                    confidence_label = "Low"
                    
                return IntelligenceVerdict(
                    verdict=validate_verdict(data.get("verdict"), default="UNVERIFIABLE"),
                    confidence=raw_confidence,
                    confidence_label=confidence_label,
                    one_line_verdict=escape_html_entities(data.get("one_line_verdict", "")),
                    full_reasoning=escape_html_entities(data.get("full_reasoning", "")),
                    what_is_true=escape_html_entities(data.get("what_is_true", "")),
                    what_is_false=escape_html_entities(data.get("what_is_false", "")),
                    what_is_unclear=escape_html_entities(data.get("what_is_unclear", "")),
                    strongest_evidence_for=escape_html_entities(data.get("strongest_evidence_for", "")),
                    strongest_evidence_against=escape_html_entities(data.get("strongest_evidence_against", "")),
                    source_quality_note=escape_html_entities(data.get("source_quality_note", ""))
                )
        except Exception as e:
            logger.error(f"Verdict engine failed entirely: {e}")
            
        return IntelligenceVerdict(
            verdict="UNVERIFIABLE",
            confidence=0.0,
            confidence_label="LOW",
            one_line_verdict="Verdict generation failed due to an error.",
            full_reasoning="System was unable to synthesize the verdict.",
            what_is_true="",
            what_is_false="",
            what_is_unclear="",
            strongest_evidence_for="",
            strongest_evidence_against="",
            source_quality_note=""
        )

