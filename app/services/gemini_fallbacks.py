"""Deterministic offline fallbacks for Gemini intake, embeddings, and verification."""

import hashlib
import math
import re

from app.models.claim import QuestionVerdict, VerificationQuestion
from app.models.enums import ItemCategory
from app.models.item import ExtractedAttributes, PrivateDetails

_KNOWN_COLOURS = (
    "black",
    "white",
    "brown",
    "blue",
    "navy",
    "red",
    "green",
    "silver",
    "grey",
    "gray",
    "gold",
    "pink",
    "purple",
    "yellow",
    "orange",
    "beige",
    "tan",
)

_KNOWN_BRANDS = (
    "apple",
    "samsung",
    "sony",
    "fossil",
    "nike",
    "adidas",
    "hydroflask",
    "milton",
    "dell",
    "hp",
    "lenovo",
    "asus",
    "boat",
    "jbl",
    "casio",
    "titan",
    "ray-ban",
    "wildcraft",
    "american tourister",
    "logitech",
    "bose",
    "oneplus",
    "xiaomi",
)

_KNOWN_MATERIALS = (
    "leather",
    "metal",
    "stainless steel",
    "plastic",
    "silicone",
    "canvas",
    "fabric",
    "denim",
    "glass",
    "paper",
    "rubber",
)

_PRIVATE_MARKERS = (
    "inside",
    "sticker",
    "engraved",
    "serial",
    "wallpaper",
    "initials",
    "card",
    "cash",
    "keychain",
    "pin",
    "name",
    "scratch",
    "crack",
    "note",
    "tag",
)

_ID_KEYWORDS = (
    "id card",
    "student id",
    "passport",
    "license",
    "licence",
    "aadhaar",
    "pan",
)

_EMBED_DIM = 128
_STOPWORDS = frozenset({"the", "and", "with", "has", "for", "near", "inside", "item"})


def l2_normalize(vector: list[float]) -> list[float]:
    """Normalize a float vector to unit L2 length; returns normalized vector."""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm <= 1e-12:
        return vector
    return [v / norm for v in vector]


def fallback_embedding(text: str) -> list[float]:
    """Compute deterministic bag-of-tokens hash embedding; returns unit vector."""
    vec = [0.0] * _EMBED_DIM
    tokens = re.findall(r"[a-z0-9]{2,}", text.lower())
    if not tokens:
        return vec
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:2], "big") % _EMBED_DIM
        sign = 1.0 if (digest[2] % 2 == 0) else -1.0
        vec[bucket] += sign
    return l2_normalize(vec)


def _split_clauses(report_type: str, description: str) -> tuple[list[str], list[str]]:
    """Split description into public clauses and private verification facts."""
    clauses = [c.strip() for c in re.split(r"[.;\n]+", description) if c.strip()]
    public_clauses: list[str] = []
    private_facts: list[str] = []
    for clause in clauses:
        if report_type == "found" and any(m in clause.lower() for m in _PRIVATE_MARKERS):
            private_facts.append(clause)
        else:
            public_clauses.append(clause)
    if not public_clauses and clauses:
        public_clauses.append(clauses[0])
    if report_type == "found" and not private_facts and len(clauses) > 1:
        private_facts.append(clauses[-1])
    return public_clauses, private_facts


def _extract_colours(lowered: str) -> list[str]:
    """Extract normalized colour keywords from lowercase description."""
    colours = [c for c in _KNOWN_COLOURS if re.search(rf"\b{re.escape(c)}\b", lowered)]
    if "gray" in colours and "grey" not in colours:
        colours = ["grey" if c == "gray" else c for c in colours]
    return list(dict.fromkeys(colours))


def fallback_extract_intake(
    *,
    report_type: str,
    category: ItemCategory,
    description: str,
    has_image: bool,
) -> tuple[ExtractedAttributes, PrivateDetails, bool]:
    """Extract attributes and private facts locally when Gemini is offline."""
    lowered = description.lower()
    colours = _extract_colours(lowered)
    brand = next((b.title() for b in _KNOWN_BRANDS if re.search(rf"\b{b}\b", lowered)), "")
    material = next((m for m in _KNOWN_MATERIALS if re.search(rf"\b{m}\b", lowered)), "")
    public_clauses, private_facts = _split_clauses(report_type, description)
    contains_id = category == ItemCategory.ID_CARD or any(k in lowered for k in _ID_KEYWORDS)
    if has_image and any(k in lowered for k in _ID_KEYWORDS):
        contains_id = True
    marks = [w for w in ("scratch", "dent", "sticker", "strap", "crack", "zipper") if w in lowered]
    normalized = f"{category.value}: {' '.join(public_clauses)}".strip()[:480]
    public_attrs = ExtractedAttributes(
        category=category,
        sub_type=category.value.lower(),
        colours=colours,
        brand=brand,
        material=material,
        distinguishing_marks=marks,
        visible_text=[],
        normalized_description=normalized,
        contains_personal_id=contains_id,
    )
    private_details = PrivateDetails(
        hidden_marks=marks[:3],
        contents=private_facts[:4],
        engraved_or_inside_details=private_facts[0] if private_facts else "",
        verification_facts=private_facts,
    )
    return public_attrs, private_details, False


def fallback_questions(
    public_attributes: ExtractedAttributes,
    private_details: PrivateDetails,
) -> list[VerificationQuestion]:
    """Generate 3 non-revealing verification questions from private details."""
    label = public_attributes.category.value.lower()
    prompts = [
        f"Describe any items, cards, notes, or contents inside or attached to your {label}.",
        f"What stickers, engravings, initials, or hidden wear marks are on this {label}?",
        f"Mention one specific detail (lock-screen, tag text, or inner colour) of this {label}.",
    ]
    if private_details.engraved_or_inside_details:
        prompts[0] = (
            f"What specific detail, label, or text appears inside or on the back of the {label}?"
        )
    return [VerificationQuestion(index=i + 1, prompt=p) for i, p in enumerate(prompts)]


def has_sufficient_private_details(private_details: PrivateDetails) -> bool:
    """Return True when a found item has at least 2 substantive private verification tokens."""
    combined = " ".join(
        [
            *private_details.hidden_marks,
            *private_details.contents,
            private_details.engraved_or_inside_details,
            *private_details.verification_facts,
        ]
    ).strip()
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9]{3,}", combined.lower())
        if tok not in _STOPWORDS
    }
    return len(tokens) >= 2


def deterministic_evaluate(
    questions: list[VerificationQuestion],
    private_details: PrivateDetails,
    answers: list[str],
) -> tuple[list[QuestionVerdict], float]:
    """Compare claimant answers against private facts; returns (verdicts, confidence)."""
    facts_text = " ".join(
        [
            *private_details.hidden_marks,
            *private_details.contents,
            private_details.engraved_or_inside_details,
            *private_details.verification_facts,
        ]
    ).lower()
    fact_tokens = {t for t in re.findall(r"[a-z0-9]{3,}", facts_text) if t not in _STOPWORDS}
    verdicts: list[QuestionVerdict] = []
    answer_tokens: set[str] = set()
    for question, ans in zip(questions, answers, strict=True):
        toks = set(re.findall(r"[a-z0-9]{3,}", ans.lower()))
        answer_tokens.update(toks)
        overlap = toks & fact_tokens
        passed = bool(overlap)
        conf = min(1.0, 0.55 + 0.15 * len(overlap)) if passed else 0.15
        reason = (
            f"Matched {len(overlap)} private detail keyword(s)."
            if passed
            else "Answer did not match recorded private item details."
        )
        verdicts.append(
            QuestionVerdict(
                index=question.index, passed=passed, confidence=round(conf, 2), reason=reason
            )
        )
    if not fact_tokens:
        return verdicts, 0.0
    coverage = len(answer_tokens & fact_tokens) / min(len(fact_tokens), 4)
    avg_conf = sum(v.confidence for v in verdicts) / len(verdicts)
    return verdicts, round(min(1.0, 0.6 * coverage + 0.4 * avg_conf), 4)
