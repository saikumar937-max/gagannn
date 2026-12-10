"""Matching Agent: cheap pre-filtering, pure weighted scoring, and match explanations."""

import math
from datetime import timedelta
from uuid import uuid4

from pydantic import BaseModel

from app.agents.base import BaseAgent, build_activity_entry
from app.config import (
    COMPATIBLE_CATEGORIES,
    LOST_TIME_TOLERANCE_MINUTES,
    MATCH_SCORE_THRESHOLD,
    MATCH_WEIGHTS,
    MAX_CAMPUS_DISTANCE_METERS,
    MAX_TIME_WINDOW_DAYS,
)
from app.models.agent_log import AgentActivityEntry
from app.models.enums import ItemStatus, ReportType
from app.models.item import ExtractedAttributes, ItemRecord, ensure_utc
from app.models.match import MatchRecord, MatchScoreBreakdown
from app.repositories.base import ItemRepository, MatchRepository
from app.services.geo import location_distance_meters

_ACTIVE_MATCH_STATUSES = frozenset({ItemStatus.REPORTED, ItemStatus.MATCHED, ItemStatus.CLAIMED})


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity clamped to [0.0, 1.0]."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a <= 1e-12 or norm_b <= 1e-12:
        return 0.0
    return round(max(0.0, min(1.0, dot / (norm_a * norm_b))), 4)


def _jaccard_score(set_a: set[str], set_b: set[str]) -> float:
    """Return Jaccard overlap in [0.0, 1.0] for two normalized string sets."""
    return len(set_a & set_b) / len(set_a | set_b)


def compute_attribute_overlap(
    lost_attrs: ExtractedAttributes,
    found_attrs: ExtractedAttributes,
) -> float:
    """Score physical attribute similarity across category, colours, brand, material, and marks."""
    parts: list[tuple[float, float]] = [
        (1.0 if lost_attrs.category == found_attrs.category else 0.5, 0.25)
    ]
    lost_c = {c.lower().strip() for c in lost_attrs.colours if c.strip()}
    found_c = {c.lower().strip() for c in found_attrs.colours if c.strip()}
    if lost_c and found_c:
        parts.append((_jaccard_score(lost_c, found_c), 0.30))
    elif not lost_c and not found_c:
        parts.append((0.4, 0.15))

    if lost_attrs.brand.strip() and found_attrs.brand.strip():
        parts.append((1.0 if lost_attrs.brand.lower() == found_attrs.brand.lower() else 0.0, 0.25))
    if lost_attrs.material.strip() and found_attrs.material.strip():
        parts.append(
            (1.0 if lost_attrs.material.lower() == found_attrs.material.lower() else 0.0, 0.10)
        )
    lost_m = {m.lower().strip() for m in lost_attrs.distinguishing_marks if m.strip()}
    found_m = {m.lower().strip() for m in found_attrs.distinguishing_marks if m.strip()}
    if lost_m and found_m:
        parts.append((_jaccard_score(lost_m, found_m), 0.10))

    total_weight = sum(w for _, w in parts)
    return round(max(0.0, min(1.0, sum(v * w for v, w in parts) / total_weight)), 4)


def compute_time_proximity(lost_item: ItemRecord, found_item: ItemRecord) -> float:
    """Compute time proximity in [0.0, 1.0]; closer timestamps after loss score higher."""
    delta_seconds = (
        ensure_utc(found_item.event_timestamp) - ensure_utc(lost_item.event_timestamp)
    ).total_seconds()
    delta_hours = max(0.0, delta_seconds / 3600.0)
    return round(max(0.0, min(1.0, 1.0 - (delta_hours / float(MAX_TIME_WINDOW_DAYS * 24)))), 4)


def compute_location_proximity(lost_item: ItemRecord, found_item: ItemRecord) -> float:
    """Compute haversine proximity in [0.0, 1.0] within MAX_CAMPUS_DISTANCE_METERS."""
    distance_m = location_distance_meters(lost_item.location, found_item.location)
    scale_m = min(MAX_CAMPUS_DISTANCE_METERS, 600.0)
    return round(max(0.0, min(1.0, 1.0 - (distance_m / scale_m))), 4)


def passes_prefilter(source: ItemRecord, candidate: ItemRecord) -> bool:
    """Cheap deterministic filter before scoring: type, status, category, time, and distance."""
    if source.id == candidate.id or source.report_type == candidate.report_type:
        return False
    if (
        source.status not in _ACTIVE_MATCH_STATUSES
        or candidate.status not in _ACTIVE_MATCH_STATUSES
    ):
        return False
    lost_item, found_item = (
        (source, candidate) if source.report_type == ReportType.LOST else (candidate, source)
    )
    compatible = COMPATIBLE_CATEGORIES.get(lost_item.category, frozenset({lost_item.category}))
    if found_item.category not in compatible:
        return False
    lost_ts = ensure_utc(lost_item.event_timestamp)
    found_ts = ensure_utc(found_item.event_timestamp)
    if found_ts < lost_ts - timedelta(minutes=LOST_TIME_TOLERANCE_MINUTES):
        return False
    if (found_ts - lost_ts) > timedelta(days=MAX_TIME_WINDOW_DAYS):
        return False
    dist_m = location_distance_meters(lost_item.location, found_item.location)
    return dist_m <= MAX_CAMPUS_DISTANCE_METERS


def score_candidate(lost_item: ItemRecord, found_item: ItemRecord) -> MatchScoreBreakdown:
    """Pure weighted matching scorer combining embedding, attributes, time, and location."""
    emb_sim = cosine_similarity(lost_item.embedding, found_item.embedding)
    attr_sim = compute_attribute_overlap(lost_item.public_attributes, found_item.public_attributes)
    time_sim = compute_time_proximity(lost_item, found_item)
    loc_sim = compute_location_proximity(lost_item, found_item)
    total = (
        MATCH_WEIGHTS["embedding_similarity"] * emb_sim
        + MATCH_WEIGHTS["attribute_overlap"] * attr_sim
        + MATCH_WEIGHTS["time_proximity"] * time_sim
        + MATCH_WEIGHTS["location_proximity"] * loc_sim
    )
    return MatchScoreBreakdown(
        embedding_similarity=emb_sim,
        attribute_overlap=attr_sim,
        time_proximity=time_sim,
        location_proximity=loc_sim,
        total_score=round(max(0.0, min(1.0, total)), 4),
    )


def _format_time_delta(lost_item: ItemRecord, found_item: ItemRecord) -> str:
    """Format elapsed time between lost and found timestamps in plain English."""
    delta_s = (
        ensure_utc(found_item.event_timestamp) - ensure_utc(lost_item.event_timestamp)
    ).total_seconds()
    hours = max(0.0, delta_s / 3600.0)
    if hours < 1.0:
        return f"{max(1, round(hours * 60))} min after it was lost"
    if hours < 48.0:
        return f"{hours:.1f} hours after it was lost"
    return f"{hours / 24.0:.1f} days after it was lost"


def build_match_explanation(
    lost_item: ItemRecord,
    found_item: ItemRecord,
    breakdown: MatchScoreBreakdown,
) -> str:
    """Generate a plain-English explanation describing why two reports matched."""
    reasons: list[str] = []
    lost_a, found_a = lost_item.public_attributes, found_item.public_attributes
    if lost_a.brand and found_a.brand and lost_a.brand.lower() == found_a.brand.lower():
        reasons.append(f"Same brand ({found_a.brand})")
    shared = sorted({c.lower() for c in lost_a.colours} & {c.lower() for c in found_a.colours})
    if shared:
        reasons.append(f"matching colour ({', '.join(shared)})")
    elif lost_a.category == found_a.category:
        reasons.append(f"same category ({found_a.category.value})")
    if breakdown.embedding_similarity >= 0.5:
        reasons.append("high description similarity")
    dist_m = round(location_distance_meters(lost_item.location, found_item.location))
    loc_text = (
        f"same location ({found_item.location.value})"
        if dist_m == 0
        else f"found {dist_m} m away"
    )
    reasons.append(loc_text)
    reasons.append(_format_time_delta(lost_item, found_item))
    sentence = ", ".join(reasons)
    return sentence[0].upper() + sentence[1:] if sentence else "Attribute and proximity match"


class MatchingInput(BaseModel):
    """Typed input passed to the Matching Agent."""

    source_item_id: str


class MatchingOutput(BaseModel):
    """Typed output produced by the Matching Agent."""

    source_item_id: str
    matches_created: list[MatchRecord]
    candidates_evaluated: int
    activity_entry: AgentActivityEntry


class MatchingAgent(BaseAgent[MatchingInput, MatchingOutput]):
    """Autonomously pre-filters, scores, ranks, and explains cross-report matches."""

    name = "Matching Agent"

    def __init__(
        self,
        items: ItemRepository,
        matches: MatchRepository,
        threshold: float = MATCH_SCORE_THRESHOLD,
    ) -> None:
        self.items = items
        self.matches = matches
        self.threshold = threshold

    def run(self, payload: MatchingInput) -> MatchingOutput:
        """Find, score, and persist matches above threshold; raises ValueError if missing."""
        source = self.items.get(payload.source_item_id)
        if source is None:
            raise ValueError(f"Item {payload.source_item_id} not found for matching.")
        opposite = ReportType.FOUND if source.report_type == ReportType.LOST else ReportType.LOST
        candidates = self.items.list_all_by_type(opposite)
        filtered = [cand for cand in candidates if passes_prefilter(source, cand)]
        scored = [
            rec for cand in filtered if (rec := self._score_and_save(source, cand)) is not None
        ]
        scored.sort(key=lambda m: m.score, reverse=True)
        summary = (
            f"evaluated {len(filtered)} pre-filtered candidate(s) out of {len(candidates)}; "
            f"identified {len(scored)} match(es) above {self.threshold:.2f} threshold"
        )
        return MatchingOutput(
            source_item_id=source.id,
            matches_created=scored,
            candidates_evaluated=len(filtered),
            activity_entry=build_activity_entry(self.name, "matching_completed", summary),
        )

    def _score_and_save(self, source: ItemRecord, cand: ItemRecord) -> MatchRecord | None:
        """Score one pre-filtered pair and save if above threshold; returns MatchRecord or None."""
        lost_item, found_item = (
            (source, cand) if source.report_type == ReportType.LOST else (cand, source)
        )
        breakdown = score_candidate(lost_item, found_item)
        if breakdown.total_score < self.threshold:
            return None
        existing = self.matches.get_by_pair(lost_item.id, found_item.id)
        record = MatchRecord(
            id=existing.id if existing else f"m_{uuid4().hex[:12]}",
            lost_item_id=lost_item.id,
            found_item_id=found_item.id,
            score=breakdown.total_score,
            breakdown=breakdown,
            explanation=build_match_explanation(lost_item, found_item, breakdown),
        )
        return self.matches.save(record)
