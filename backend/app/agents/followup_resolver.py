"""Context-aware conversational follow-up and reference resolution."""

from __future__ import annotations

import re
from typing import List, Optional

from pydantic import BaseModel, Field

_ORDINAL_PATTERNS = [
    (re.compile(r"\b(?:first|1st)\s+(?:one|option|choice|model|phone|product|item)\b", re.IGNORECASE), 0),
    (re.compile(r"\b(?:second|2nd)\s+(?:one|option|choice|model|phone|product|item)\b", re.IGNORECASE), 1),
    (re.compile(r"\b(?:third|3rd)\s+(?:one|option|choice|model|phone|product|item)\b", re.IGNORECASE), 2),
]

_ANAPHORA_RE = re.compile(
    r"\b(?:that\s+product|that\s+one|this\s+product|this\s+one|previous\s+option|the\s+earlier|"
    r"what\s+you\s+mentioned|its\s+price|its\s+cost|its\s+link|its\s+purchase\s+link|"
    r"give\s+me\s+its|is\s+it\s+available|can\s+i\s+buy\s+(?:this|it)|is\s+it\s+cheaper|"
    r"show\s+me\s+alternatives|other\s+options|compare\s+them)\b",
    re.IGNORECASE,
)

_BOLD_LIST_OPTION_RE = re.compile(
    r"^\s*(?:\d+[\.\)]|\-|\*)\s+\*\*([^*\n]{2,65})\*\*",
    re.MULTILINE,
)

_NUMBERED_OPTION_RE = re.compile(
    r"^\s*(?:\d+[\.\)]|\-|\*)\s+\*{0,2}([A-Z][A-Za-z0-9\s\-\+\./\(\)]{2,60}?)(?:\*{0,2})(?:\s*(?::|—|-|\n|$))",
    re.MULTILINE,
)

_PRODUCT_MENTION_RE = re.compile(
    r"\b((?:Apple\s+)?iPhone\s+\d{1,2}(?:\s*(?:Pro\s+Max|Pro|Plus|Mini|Air|SE(?:\s*\d+)?))?|"
    r"iPhone\s+SE(?:\s*(?:\d+(?:th|rd|nd|st)\s+Gen|\d{4}))?|"
    r"(?:Google\s+)?Pixel\s+\d+[a-zA-Z]?(?:\s+Pro)?|"
    r"(?:Samsung\s+)?Galaxy\s+[A-Z]\d+(?:\s*(?:Ultra|Plus|\+|FE))?|"
    r"MacBook\s+(?:Air|Pro)(?:\s+M\d)?|"
    r"iPad\s*(?:Pro|Air|Mini)?)\b",
    re.IGNORECASE,
)


class FollowUpResolution(BaseModel):
    is_followup: bool = False
    resolved_entity: Optional[str] = None
    resolved_search_query: Optional[str] = None
    active_topic: Optional[str] = None
    options_found: List[str] = Field(default_factory=list)
    ambiguous: bool = False
    clarification_candidates: List[str] = Field(default_factory=list)
    context_note: Optional[str] = None


class FollowUpResolver:
    """Resolves conversational pronouns, ordinals, and product alternatives from recent history."""

    @staticmethod
    def _extract_last_ai_text(conversation_history_text: str | None) -> str:
        if not conversation_history_text:
            return ""
        chunks = re.split(r"\n(?=(?:CUSTOMER|AI):)", conversation_history_text)
        for ch in reversed(chunks):
            if ch.startswith("AI:"):
                return ch[3:].strip()
        return ""

    @staticmethod
    def _extract_options(ai_text: str) -> List[str]:
        options: List[str] = []
        skip_headings = {
            "product name", "availability", "current india price", "key specifications",
            "official purchase link", "source information", "last checked", "summary",
            "authorized retailer alternatives", "announcement status", "release status",
        }
        for pattern in (_BOLD_LIST_OPTION_RE, _NUMBERED_OPTION_RE):
            for match in pattern.finditer(ai_text or ""):
                candidate = " ".join(match.group(1).split()).strip(" .:-")
                low = candidate.lower()
                if len(candidate) < 3 or low in skip_headings:
                    continue
                if candidate not in options:
                    options.append(candidate)
            if options:
                break
        if not options:
            for m in _PRODUCT_MENTION_RE.finditer(ai_text or ""):
                prod = " ".join(m.group(1).split())
                if prod not in options:
                    options.append(prod)
        return options[:5]

    @staticmethod
    def _extract_latest_product(history_text: str | None, previous_chats_context: str | None) -> Optional[str]:
        combined = "\n".join(filter(None, [history_text, previous_chats_context]))
        matches = list(_PRODUCT_MENTION_RE.finditer(combined))
        if not matches:
            return None
        return " ".join(matches[-1].group(1).split())

    def resolve(
        self,
        message: str,
        *,
        conversation_history_text: str | None = None,
        previous_chats_context: str | None = None,
    ) -> FollowUpResolution:
        raw = (message or "").strip()
        if not raw or (not conversation_history_text and not previous_chats_context):
            return FollowUpResolution(is_followup=False)

        last_ai = self._extract_last_ai_text(conversation_history_text)
        options = self._extract_options(last_ai)
        latest_product = self._extract_latest_product(conversation_history_text, previous_chats_context)
        explicit_in_msg = list(_PRODUCT_MENTION_RE.finditer(raw))

        # Case 1: Explicit ordinal reference like "What about the second option?"
        for pat, idx in _ORDINAL_PATTERNS:
            if pat.search(raw):
                if idx < len(options):
                    target = options[idx]
                    return FollowUpResolution(
                        is_followup=True,
                        resolved_entity=target,
                        resolved_search_query=f"{target} India price buy availability",
                        active_topic=target,
                        options_found=options,
                        context_note=f"Customer referred to option #{idx + 1} from previous response: '{target}'.",
                    )
                if options:
                    return FollowUpResolution(
                        is_followup=True,
                        options_found=options,
                        ambiguous=True,
                        clarification_candidates=options[:3],
                        context_note=(
                            f"Customer asked for option #{idx + 1}, which could not be uniquely matched among: {', '.join(options)}."
                        ),
                    )

        # Case 2: Explicit entity in follow-up like "Show me iPhone SE options." following an iPhone discussion
        if explicit_in_msg and (latest_product or options):
            new_entity = " ".join(explicit_in_msg[-1].group(1).split())
            prior_ref = latest_product or (options[0] if options else None)
            if prior_ref and prior_ref.lower() != new_entity.lower():
                return FollowUpResolution(
                    is_followup=True,
                    resolved_entity=new_entity,
                    resolved_search_query=f"{new_entity} India price official store buy",
                    active_topic=prior_ref,
                    options_found=options,
                    context_note=f"Follow-up exploring '{new_entity}' continuing the earlier discussion of '{prior_ref}'.",
                )

        # Case 3: Pronoun / anaphora follow-up like "Is it cheaper?", "Give me its purchase link.", "Can I buy this product right now?"
        if _ANAPHORA_RE.search(raw):
            # If user asked for alternatives explicitly
            if "alternative" in raw.lower() or "other option" in raw.lower():
                anchor = latest_product or (options[0] if options else "smartphone")
                return FollowUpResolution(
                    is_followup=True,
                    resolved_entity=anchor,
                    resolved_search_query=f"{anchor} alternatives India price official store",
                    active_topic=anchor,
                    options_found=options,
                    context_note=f"Customer asked for alternatives to '{anchor}'.",
                )

            # Check if ambiguous (multiple numbered options offered and no single clear referent)
            product_options = [o for o in options if _PRODUCT_MENTION_RE.search(o)]
            if len(product_options) >= 2 and not any(pat.search(raw) for pat, _ in _ORDINAL_PATTERNS):
                # If customer clearly said "this product" and latest_product was the customer's focal subject, check:
                if len(set(o.lower() for o in product_options)) > 1 and "compare" not in raw.lower():
                    # Default safely: mark ambiguous if multiple distinct product options were presented in the last turn
                    # UNLESS the user is referring back to the single newest entity they named in their own prior turn.
                    last_cust = ""
                    for ch in reversed(re.split(r"\n(?=(?:CUSTOMER|AI):)", conversation_history_text or "")):
                        if ch.startswith("CUSTOMER:"):
                            last_cust = ch[9:].strip()
                            break
                    cust_prods = list(_PRODUCT_MENTION_RE.finditer(last_cust))
                    if len(cust_prods) == 1 and len(product_options) > 1 and "cheaper" not in raw.lower():
                        anchor = " ".join(cust_prods[0].group(1).split())
                        return FollowUpResolution(
                            is_followup=True,
                            resolved_entity=anchor,
                            resolved_search_query=f"{anchor} India price availability official link",
                            active_topic=anchor,
                            options_found=options,
                            context_note=f"Customer reference resolved to previously discussed product '{anchor}'.",
                        )
                    return FollowUpResolution(
                        is_followup=True,
                        resolved_entity=product_options[0],
                        active_topic=latest_product or product_options[0],
                        options_found=product_options,
                        ambiguous=True,
                        clarification_candidates=product_options[:3],
                        context_note=(
                            f"Multiple options were discussed ({', '.join(product_options[:3])}); "
                            "confirm which option the customer means before assuming."
                        ),
                    )

            target = latest_product or (options[0] if options else None)
            if target:
                return FollowUpResolution(
                    is_followup=True,
                    resolved_entity=target,
                    resolved_search_query=f"{target} India price availability official buy link",
                    active_topic=target,
                    options_found=options,
                    context_note=f"Resolved reference ('it'/'this product') to '{target}' from recent context.",
                )

        return FollowUpResolution(is_followup=False, active_topic=latest_product, options_found=options)
