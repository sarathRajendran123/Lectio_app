"""
LECTIO — Metadata-Content Alignment Agent

Checks whether the formal course metadata (CLOs from the module manual /
syllabus) is reflected in the actual course content (slides, transcripts,
reading materials).

Scoring per CLO:
  retrieval_score  = best retrieval indicator among the displayed passages
  keyword_score    = fraction of CLO keywords found in those passages
  CLO_score        = 0.5*semantic + 0.5*keyword (word stems; no Bloom share, see _audit_clo)
  Competence objectives (presenting, discussion, teamwork) are not scored against teaching material.

Overall = mean(CLO_scores)
PASS    ≥ 0.75
WARNING  0.55 – 0.74
FAIL    < 0.55
"""

import logging
import re
import uuid
from typing import List

from agents.base_agent import BaseAgent, TEACHING_TYPES, missing_material_reason
from agents.graph.state import (
    AlignmentGap, AlignmentResult, LectioWorkflowState, Node,
)
from knowledge.bloom_classifier import classify_text

logger = logging.getLogger(__name__)

_COMPETENCE = re.compile(r"(?i)\b(?:pr(?:ä|ae)sentier\w*|present(?:s|ing|ation)?\b|diskussion\w*|discussions?\b|"
    r"(?:discuss|diskutier)\w*\W+(?:\w+\W+){0,3}(?:results?|projects?|ergebnisse|projekte?)\b|(?:ergebnisse|projekte?)\b[^.;]{0,30}\bdiskutier\w*|"
    r"teams?\b|teamarbeit|gruppenarbeit|group\s+work|kommunizier\w*|communicat\w*)")
# "Discuss" alone is a verb of understanding ("discuss the ethical risks"): it counts here only for one's own results or project.
# A competence verb next to subject matter ("present the transformer architecture") is still content.
_CONTENT_HINT = re.compile(r"(?i)\b(?:architektur\w*|architecture\w*|algorithm\w*)\b")

PASS_THRESHOLD    = 0.75
WARNING_THRESHOLD = 0.55


class MetadataContentAlignmentAgent(BaseAgent):
    name = "metadata_content_agent"
    unclear = False      # the last objective had no clear match, only closest passages

    def run(self, state: LectioWorkflowState) -> LectioWorkflowState:
        course_id = state["course_id"]
        modules   = state.get("modules", [])

        if not modules:
            logger.warning("[MetaContent] No modules in state — skipping")
            return self._store_result(state, AlignmentResult(
                agent_name=self.name,
                report_type="metadata_content",
                overall_score=0.0,
                status="needs_review",
                findings={"reason": "No course structure yet: upload a syllabus or module manual (or enter the modules in Course setup) so the stated objectives can be compared with the teaching material."},
            ))

        all_clos  = []
        for mod in modules:
            for clo in mod.get("clos", []):
                all_clos.append({**clo, "module_title": mod["title"]})

        if not all_clos:
            logger.warning("[MetaContent] No CLOs defined — cannot audit")
            return self._store_result(state, AlignmentResult(
                agent_name=self.name,
                report_type="metadata_content",
                overall_score=0.0,
                status="needs_review",
                findings={"reason": "No learning objectives found: none are stated in the uploaded syllabus or module manual and none could be derived. Add them in Course setup or upload the module manual."},
            ))

        reason = missing_material_reason(state, TEACHING_TYPES, "lecture slides, a transcript or a reading", "the objectives")
        if reason:
            return self._store_result(state, AlignmentResult(
                agent_name=self.name, report_type="metadata_content", overall_score=0.0,
                status="needs_review", findings={"reason": reason}))

        gaps:   List[AlignmentGap] = []
        scores: List[float] = []
        findings: dict = {"clo_scores": []}
        total_tokens = 0
        translation_failures = False
        translations = {}
        from config import settings
        lexical_live = settings.runtime_mode == 'live' and getattr(settings, 'retrieval_backend', 'neural') == 'lexical'

        competence = []
        for clo in all_clos:
            # Presenting, discussing, teamwork and reflection are shown by what students do, not by what the
            # teaching material says. Absence from slides is no evidence either way: list these for the
            # assessment check instead of scoring them as uncovered content.
            if _COMPETENCE.search(clo['text']) and not _CONTENT_HINT.search(clo['text']):
                competence.append(clo.get('code', '?'))
                findings["clo_scores"].append({"code": clo.get("code", "?"), "text": clo["text"][:120], "score": None,
                    "evidence_chunk_ids": [], "status": "not_assessable",
                    "reason": "Competence objective (presenting, discussion, teamwork or reflection): teaching material cannot show it; check the assessment."})
                continue
            from config import settings
            from agents.cross_language import search_translation
            translated, translation_tokens, translation_status = search_translation(
                clo['text'], settings.runtime_mode == 'live' and bool(getattr(settings, 'llm_ready', False) or (getattr(settings, 'active_api_key', '') and getattr(settings, 'active_model', ''))), self._invoke)
            self.search_query = translated
            score, gap, tokens = self._audit_clo(clo, course_id)
            scores.append(score)
            total_tokens += tokens + translation_tokens
            if translated:
                translations[clo['text']] = translated
            translation_failures = translation_failures or translation_status == 'failed'
            findings["clo_scores"].append({
                "code":    clo.get("code", "?"),
                "text":    clo["text"][:120],
                "score":   round(score, 3),
                "evidence_chunk_ids": getattr(self,"last_evidence",[]),
                "search_translation": translated,
                "translation_status": translation_status,
                "unclear": self.unclear,
                "status":  "needs_review" if translation_status == 'failed' or self.unclear or (lexical_live and score < WARNING_THRESHOLD) else "pass" if score >= PASS_THRESHOLD else
                           "warning" if score >= WARNING_THRESHOLD else "fail",
            })
            if gap:
                gaps.append(gap)

        if competence:
            findings['competence_objectives'] = {'codes': competence, 'note': 'Not scored against teaching material; '
                'these objectives are demonstrated in assessed work (presentations, projects, discussions).'}
        if not scores:
            findings['reason'] = 'Every objective is a competence objective that teaching material cannot show; check the assessment instead.'
            return self._store_result(state, AlignmentResult(agent_name=self.name, report_type="metadata_content",
                overall_score=0.0, status="needs_review", findings=findings))
        overall = sum(scores) / len(scores) if scores else 0.0
        status  = (
            "pass"    if overall >= PASS_THRESHOLD    else
            "warning" if overall >= WARNING_THRESHOLD else
            "fail"
        )
        if translation_failures:
            status = 'needs_review'
            findings['translation_notice'] = 'Search translation failed for at least one objective; cross-language coverage is uncertain.'
        if lexical_live:
            findings['retrieval_notice'] = ('Lexical retrieval may miss relevant material, especially across languages. '
                                             'Low scores indicate evidence needing review, not proven missing coverage.')
            if overall < WARNING_THRESHOLD:
                status = 'needs_review'

        result = AlignmentResult(
            agent_name=self.name,
            report_type="metadata_content",
            overall_score=round(overall, 4),
            status=status,
            gaps=gaps,
            findings=findings,
            recommendations=self._recommendations(gaps),
        )

        logger.info(
            f"[MetaContent] Score={overall:.3f} ({status}) | "
            f"{len(gaps)} gaps | {len(all_clos)} CLOs checked"
        )
        updated = self._store_result(state, result)
        updated["total_tokens"] = state.get("total_tokens", 0) + total_tokens
        updated['search_translations'] = translations
        return updated

    # ── Per-CLO audit ─────────────────────────────────────────────────────────

    def _audit_clo(self, clo: dict, course_id: str) -> tuple[float, AlignmentGap | None, int]:
        clo_text  = clo["text"]
        clo_code  = clo.get("code", "CLO?")
        tokens    = 0

        # Search the complete objective in its original language and, when
        # available, its translation. A short phrase's similarity measures a
        # different question and must not be ranked against the full objective.
        # A bounded top_k also allows the neural retriever to rerank candidates.
        from itertools import zip_longest
        from config import settings
        from agents.evidence_selection import useful_evidence

        top_k = 10 if settings.runtime_mode == 'live' and getattr(settings, 'retrieval_backend', 'neural') == 'neural' else 40
        where = {"artifact_type": {"$in": ["slides", "transcript", "reading", "other"]}}
        original = self._retrieve(query=clo_text, course_id=course_id, top_k=top_k, where=where)
        translated = getattr(self, 'search_query', None)
        translation = self._retrieve(query=translated, course_id=course_id, top_k=top_k, where=where) if translated else []
        # Interleave the ranked lists without comparing scores from different
        # queries. Duplicate passages are retained only at their earliest rank.
        candidates = [chunk for pair in zip_longest(original, translation) for chunk in pair if chunk is not None]
        # Nothing passed the reranker's cut-off. That is no proof of absence: it also drops taught material in other
        # words. Score the closest passages instead of 0.0 and ask the lecturer to check them.
        no_match = not candidates
        if no_match:
            closest = [self._closest(q, course_id, top_k, where) for q in (clo_text, translated) if q]
            candidates = [chunk for pair in zip_longest(*closest) for chunk in pair if chunk is not None]
        chunks = useful_evidence(candidates, limit=3, preserve_order=True,
                                 objective_text=clo_text + ' ' + (translated or ''))
        self.unclear = no_match and bool(chunks)

        self.last_evidence = [c.chunk_id for c in chunks[:3]]
        if not chunks:
            gap = AlignmentGap(
                gap_id=str(uuid.uuid4()),
                gap_type="clo_not_covered",
                severity="warning",
                description=f"{clo_code}: No supporting evidence found in the supplied materials; missing documents or independent study may explain this.",
                affected_entity_type="clo",
                affected_entity_id=clo.get("id"),
                score=0.0,
                recommendation="Check the uploaded materials, language, and independent study before making changes.",
            )
            return 0.0, gap, tokens

        # Semantic score — best chunk similarity
        # This indicator is calculated from the same three passages displayed
        # to the lecturer, not from unseen or phrase-only matches.
        semantic_score = max(c.score for c in chunks)

        # Keyword score — CLO keywords in retrieved texts
        # Word stems, not exact substrings: German inflection and compounds ("neuronaler" / "neuronale")
        # must meet. Only the passages shown to the lecturer count.
        from services.delivery_check import stems
        combined_stems = stems(" ".join(c.text for c in chunks))
        keyword_groups = [stems(" ".join(self._extract_keywords(clo_text)))]
        if translated:
            keyword_groups.append(stems(" ".join(self._extract_keywords(translated))))
        keyword_score = max(len(words & combined_stems) / max(len(words), 1) for words in keyword_groups)

        # No Bloom share: slides describe content, so their wording reads as "understand" whatever the
        # objective's level. The student's level shows in assessments (content_assessment checks it).
        final = 0.5 * semantic_score + 0.5 * keyword_score

        gap = None
        if final < WARNING_THRESHOLD:
            sev = "warning" if self.unclear or settings.runtime_mode == 'live' and getattr(settings, 'retrieval_backend', 'neural') == 'lexical' else ("critical" if final < 0.4 else "warning")
            gap = AlignmentGap(
                gap_id=str(uuid.uuid4()),
                gap_type="clo_not_covered",
                severity=sev,
                description=(
                    f"{clo_code}: Unclear, please check. No passage clearly matches this objective; it may be taught in "
                    f"other words or not at all. The closest passages reach a similarity of {semantic_score:.2f} and "
                    f"contain {keyword_score:.0%} of its key words."
                ) if self.unclear else (
                    f"{clo_code} coverage score {final:.2f} is below threshold. "
                    f"Keyword coverage: {keyword_score:.0%}. "
                    f"Best retrieval match: {semantic_score:.2f}."
                ),
                affected_entity_type="clo",
                affected_entity_id=clo.get("id"),
                score=round(final, 4),
                recommendation=(
                    "Review the evidence, source completeness and translation before changing course content."
                ),
                evidence_chunk_ids=[c.chunk_id for c in chunks[:3]],
            )

        return final, gap, tokens

    def _extract_keywords(self, text: str) -> List[str]:
        """Extract meaningful keywords from a CLO (strip stop words)."""
        stop = {
            "the", "a", "an", "and", "or", "to", "be", "able", "will",
            "should", "can", "of", "in", "on", "at", "by", "for",
            "with", "this", "that", "is", "are", "students",
        }
        from rag.lexical import STOP as multilingual_stopwords
        words = re.findall(r"\b[^\W\d_]{3,}\b", text.lower(), flags=re.UNICODE)
        return [w for w in words if w not in stop and w not in multilingual_stopwords]

    def _bloom_score(self, clo_level: str, content_text: str) -> float:
        """Check if course content addresses the CLO's cognitive level."""
        level_map = {
            "remember": 1, "understand": 2, "apply": 3,
            "analyse": 4, "evaluate": 5, "create": 6,
        }
        content_level, _ = classify_text(content_text[:2000])
        if not content_level:
            return 0.5   # Cannot determine — neutral score

        diff = abs(
            level_map.get(clo_level, 3) - level_map.get(content_level, 3)
        )
        return {0: 1.0, 1: 0.7, 2: 0.4}.get(diff, 0.1)

    def _recommendations(self, gaps: List[AlignmentGap]) -> List[str]:
        recs = []
        critical = [g for g in gaps if g.severity == "critical"]
        if critical:
            recs.append(
                f"{len(critical)} CLO(s) have weak retrieved evidence. "
                "Review the sources and extraction before deciding on changes."
            )
        warnings = [g for g in gaps if g.severity == "warning"]
        if warnings:
            recs.append(
                f"{len(warnings)} CLO(s) need evidence review. "
                "Check the uploaded material and independent study."
            )
        return recs

    def _store_result(self, state: LectioWorkflowState, result: AlignmentResult) -> dict:
        results = dict(state.get("alignment_results", {}))
        results["metadata_content"] = result
        return {**state, "alignment_results": results, "current_node": Node.DIRECTOR}
