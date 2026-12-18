"""Extensible issue classification, environment extraction, and frustration detection."""

from __future__ import annotations

import re
from enum import Enum
from typing import Dict, List

from pydantic import BaseModel, Field


class IssueCategory(str, Enum):
    AUTHENTICATION = "authentication"
    PAYMENT = "payment"
    ORDER = "order"
    DELIVERY = "delivery"
    ACCOUNT = "account"
    TECHNICAL_ERROR = "technical_error"
    PRODUCT = "product"
    GENERAL_INQUIRY = "general_inquiry"


_CATEGORY_KEYWORDS: Dict[IssueCategory, List[str]] = {
    IssueCategory.AUTHENTICATION: [
        "login", "log in", "sign in", "signin", "password", "2fa", "mfa", "otp",
        "locked out", "authentication", "verification code", "sso", "session expired",
        "cannot access my account", "can't access my account",
        "లాగిన్", "పాస్‌వర్డ్", "పాస్వర్డ్", "ఓటీపీ", "అకౌంట్ లాక్",
    ],
    IssueCategory.PAYMENT: [
        "payment", "card", "credit card", "debit", "billing", "invoice", "charge",
        "charged", "refund", "declined", "transaction", "checkout", "paypal", "stripe",
        "subscription fee", "double charge",
        "పేమెంట్", "చెల్లింపు", "కార్డు", "రీఫండ్", "డబుల్ ఛార్జ్", "బిల్లింగ్", "డబ్బులు",
    ],
    IssueCategory.ORDER: [
        "order", "purchase", "cancel order", "order number", "receipt", "confirmation",
        "item missing", "wrong item", "exchange", "return",
        "ఆర్డర్", "రసీదు", "కొనుగోలు", "క్యాన్సిల్ ఆర్డర్",
    ],
    IssueCategory.DELIVERY: [
        "delivery", "shipping", "shipped", "tracking", "package", "courier", "delayed",
        "arrived", "transit", "lost package", "address",
        "డెలివరీ", "షిప్పింగ్", "ట్రాకింగ్", "ప్యాకేజీ", "కొరియర్", "చిరునామా",
    ],
    IssueCategory.ACCOUNT: [
        "account", "profile", "email address", "username", "plan", "subscription",
        "tier", "upgrade", "downgrade", "delete account", "settings", "permissions",
        "అకౌంట్", "ప్రొఫైల్", "సెట్టింగ్స్", "ఇమెయిల్", "ప్లాన్",
    ],
    IssueCategory.TECHNICAL_ERROR: [
        "error", "bug", "crash", "500", "404", "403", "timeout", "upload", "pdf",
        "loading", "freeze", "blank screen", "api", "sync", "broken", "failed to load",
        "not working", "exception",
        "ఎర్రర్", "క్రాష్", "పని చేయడం లేదు", "పని చేయట్లేదు", "ఓపెన్ కావడం లేదు", "లోడ్ కావడం లేదు", "ఆగిపోతుంది",
    ],
    IssueCategory.PRODUCT: [
        "feature", "how to use", "compatibility", "warranty", "specification",
        "defect", "damaged", "quality", "manual", "setup",
        "ఫీచర్", "వారంటీ", "ఎలా వాడాలి", "సెటప్",
    ],
}

_ESCALATION_SIGNALS = (
    "still not working",
    "tried everything",
    "multiple times",
    "again",
    "escalate",
    "supervisor",
    "urgent",
    "nothing works",
    "already tried",
    "repeatedly",
)

_HIGH_FRUSTRATION_SIGNALS = (
    "ridiculous",
    "unacceptable",
    "useless",
    "fed up",
    "sick of",
    "waste of time",
    "cancel my account",
    "worst support",
    "terrible",
    "furious",
    "angry",
    "how many times",
    "repeating myself",
    "stop asking me",
    "already told you",
    "ఎన్ని సార్లు",
    "చెప్పాను కదా",
    "అదే సమస్య",
)

_MODERATE_FRUSTRATION_SIGNALS = (
    "same problem",
    "same issue",
    "broken again",
    "happening again",
    "came back",
    "still broken",
    "still failing",
    "still not working",
    "not fixed",
    "days ago",
    "last week",
    "frustrating",
    "annoying",
    "tired of",
    "urgent",
    "asap",
    "ఇంకా వస్తుంది",
    "పని చేయడం లేదు",
    "పని చేయట్లేదు",
    "మళ్ళీ వస్తుంది",
    "అదే ప్రాబ్లమ్",
)

_ENV_PATTERNS: Dict[str, List[tuple[str, str]]] = {
    "os": [
        (r"\bwindows\s*11\b", "Windows 11"),
        (r"\bwindows\s*10\b", "Windows 10"),
        (r"\bwindows\b", "Windows"),
        (r"\bmacos\b|\bmac\s*os\b|\bmacbook\b|\bimac\b", "macOS"),
        (r"\bubuntu\b", "Ubuntu Linux"),
        (r"\blinux\b", "Linux"),
        (r"\bios\b|\biphone\b|\bipad\b", "iOS"),
        (r"\bandroid\b", "Android"),
    ],
    "browser": [
        (r"\bgoogle\s+chrome\b|\bchrome\b", "Chrome"),
        (r"\bsafari\b", "Safari"),
        (r"\bfirefox\b", "Firefox"),
        (r"\bmicrosoft\s+edge\b|\bedge\b", "Edge"),
        (r"\bbrave\b", "Brave"),
    ],
    "device": [
        (r"\biphone\b", "iPhone"),
        (r"\bipad\b", "iPad"),
        (r"\bmacbook\b", "MacBook"),
        (r"\blaptop\b|లాప్‌టాప్|లాప్టాప్", "Laptop"),
        (r"\bdesktop\b|డెస్క్‌టాప్|కంప్యూటర్", "Desktop"),
        (r"\bmobile\b|\bphone\b|\bsmartphone\b|మొబైల్|ఫోన్", "Mobile"),
        (r"\btablet\b|టాబ్లెట్", "Tablet"),
    ],
    "channel": [
        (r"\bmobile\s+app\b|\bios\s+app\b|\bandroid\s+app\b", "Mobile App"),
        (r"\bweb\s+app\b|\bbrowser\b|\bwebsite\b", "Web Browser"),
        (r"\bdesktop\s+app\b", "Desktop App"),
        (r"\bapi\b|\bsdk\b|\bcli\b", "API / Developer CLI"),
    ],
}


def extract_environment(message: str) -> Dict[str, str]:
    """Extract normalized customer environment attributes (OS, browser, device, channel) from text."""
    text = (message or "").lower()
    detected: Dict[str, str] = {}
    for field, patterns in _ENV_PATTERNS.items():
        for pattern, label in patterns:
            if re.search(pattern, text):
                detected[field] = label
                break
    return detected


_HAPPY_SIGNALS = (
    "thank you so much",
    "thanks a lot",
    "worked perfectly",
    "fixed it",
    "problem solved",
    "you saved me",
    "awesome",
    "great job",
    "happy",
)

_CONFUSED_SIGNALS = (
    "confused",
    "don't understand",
    "do not understand",
    "not sure what",
    "what does that mean",
    "i'm lost",
    "im lost",
    "explain simply",
    "new to this",
)

_DISAPPOINTED_SIGNALS = (
    "disappointed",
    "expected better",
    "unfortunately",
    "still happening",
    "not resolved",
    "let down",
    "thought it was fixed",
)

_TECH_VOCAB = {
    "api", "oauth", "oauth2", "pkce", "jwt", "token", "401", "403", "404", "500",
    "502", "503", "http", "https", "tls", "ssl", "cors", "dns", "stack trace",
    "console", "network tab", "webhook", "hmac", "sdk", "cli", "regex", "sql",
}


def detect_sentiment_and_frustration(
    message: str,
    *,
    prior_failures_count: int = 0,
) -> tuple[str, str, List[str]]:
    """Classify fine-grained customer sentiment, frustration tier, and evidence signals."""
    raw = message or ""
    low = raw.lower()
    score = 0
    signals: List[str] = []

    high_hits = [s for s in _HIGH_FRUSTRATION_SIGNALS if s in low]
    if high_hits:
        score += 3
        signals.append(f"strong frustration phrasing ({high_hits[0]})")

    mod_hits = [s for s in _MODERATE_FRUSTRATION_SIGNALS if s in low]
    if mod_hits:
        score += 2
        signals.append(f"recurring/persistent issue ({mod_hits[0]})")

    if "!!" in raw or "??" in raw:
        score += 1
        signals.append("urgent punctuation")

    caps_words = [w for w in re.findall(r"\b[A-Z]{4,}\b", raw) if w not in {"HTTP", "OAUTH", "PKCE", "ASAP", "JSON", "HMAC"}]
    if len(caps_words) >= 2:
        score += 1
        signals.append("emphatic capitalization")

    if prior_failures_count >= 3:
        score += 2
        signals.append(f"{prior_failures_count} previous failed attempts")
    elif prior_failures_count >= 1 and mod_hits:
        score += 1
        signals.append(f"{prior_failures_count} prior failed attempt")

    # Fine-grained 7-class sentiment
    if score >= 5:
        sentiment = "highly_frustrated"
    elif high_hits and score >= 3:
        sentiment = "angry"
    elif score >= 2:
        sentiment = "frustrated"
    elif any(s in low for s in _DISAPPOINTED_SIGNALS):
        sentiment = "disappointed"
        signals.append("disappointment expressed")
        score = max(score, 1)
    elif any(s in low for s in _CONFUSED_SIGNALS):
        sentiment = "confused"
        signals.append("customer asked for clearer guidance")
    elif any(s in low for s in _HAPPY_SIGNALS):
        sentiment = "happy"
    else:
        sentiment = "neutral"

    if score >= 4:
        frustration_level = "critical"
    elif score >= 2:
        frustration_level = "frustrated"
    elif score == 1:
        frustration_level = "mild"
    else:
        frustration_level = "calm"

    return sentiment, frustration_level, signals


def detect_frustration(message: str, *, prior_failures_count: int = 0) -> tuple[str, List[str]]:
    """Estimate customer frustration level ('calm', 'mild', 'frustrated', 'critical') and evidence signals."""
    _, frustration_level, signals = detect_sentiment_and_frustration(
        message, prior_failures_count=prior_failures_count
    )
    return frustration_level, signals


def detect_communication_style(message: str, *, sentiment: str = "neutral") -> tuple[str, str]:
    """Infer evidence-based (technical_level, detail_preference) from the current message."""
    low = (message or "").lower()
    tech_hits = sum(1 for term in _TECH_VOCAB if term in low)
    if any(s in low for s in _CONFUSED_SIGNALS):
        tech_level = "beginner"
    elif tech_hits >= 2:
        tech_level = "technical"
    else:
        tech_level = "balanced"

    if any(p in low for p in ("keep it short", "brief", "short answer", "tl;dr", "quick fix")):
        detail_pref = "concise"
    elif sentiment in {"frustrated", "angry", "highly_frustrated"}:
        detail_pref = "concise"
    elif any(p in low for p in ("step by step", "in detail", "detailed", "explain")):
        detail_pref = "detailed"
    else:
        detail_pref = "balanced"
    return tech_level, detail_pref


_BRAND_PREFERENCES = (
    ("apple", "Apple"),
    ("iphone", "Apple"),
    ("macbook", "Apple"),
    ("ipad", "Apple"),
    ("samsung", "Samsung"),
    ("galaxy", "Samsung"),
    ("google pixel", "Google"),
    ("pixel", "Google"),
    ("oneplus", "OnePlus"),
    ("xiaomi", "Xiaomi"),
    ("sony", "Sony"),
    ("dell", "Dell"),
    ("lenovo", "Lenovo"),
    ("hp ", "HP"),
)

_BUDGET_RE = re.compile(
    r"(?:budget(?:\s+(?:is|of|around|has\s+increased\s+to|increased\s+to|updated\s+to|changed\s+to|now))?|spend(?:\s+up\s+to)?|under|within|up\s*to)\s*"
    r"(?:is\s+|of\s+|around\s+|about\s+|to\s+)?"
    r"((?:₹|rs\.?|inr|\$|usd)\s*[\d,]+(?:\s*(?:k|thousand|lakh|lac))?|[\d,]+\s*(?:k|inr|rupees|dollars))",
    re.IGNORECASE,
)


def extract_customer_facts(message: str) -> Dict[str, str]:
    """Deterministically extract explicitly stated customer budget and brand preferences (never guessing)."""
    raw = (message or "").strip()
    if not raw:
        return {}
    facts: Dict[str, str] = {}

    # Capture latest explicit budget mention if multiple appear in the same message
    budget_matches = list(_BUDGET_RE.finditer(raw))
    if budget_matches:
        amt = " ".join(budget_matches[-1].group(1).split())
        amt = re.sub(r"^rs\.?\s*", "₹", amt, flags=re.IGNORECASE)
        amt = re.sub(r"^inr\s*", "₹", amt, flags=re.IGNORECASE)
        facts["budget"] = amt

    low = raw.lower()
    if any(cue in low for cue in ("prefer", "preference", "like ", "fan of", "only use", "stick with", "want a", "looking for")):
        for token, brand in _BRAND_PREFERENCES:
            if token in low:
                facts["brand_preference"] = brand
                break
    return facts


_TRIED_FAILURE_PATTERNS = (
    re.compile(
        r"\b(?:i\s+)?(?:already\s+)?tried\s+([^.!?\n]{3,140}?)"
        r"(?:,?\s*(?:and\s+)?(?:neither|both|nothing|none\s+of\s+(?:them|those)|it|that|this)\s+"
        r"(?:worked|helped|failed|didn'?t\s+(?:work|help|fix)|did\s+not\s+(?:work|help|fix)|fixed\s+it|resolved\s+it)"
        r"|,?\s*(?:without\s+(?:success|luck)|but\s+it\s+(?:still|didn'?t|did\s+not)))",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b([a-z0-9][a-z0-9\s\-_'/]{3,80}?)\s+(?:did\s+not|didn'?t|failed\s+to)\s+(?:work|help|fix|resolve)\b",
        re.IGNORECASE,
    ),
)
_SPLIT_ATTEMPTS_RE = re.compile(r"\s*(?:,|;|\band\b)\s*", re.IGNORECASE)


def extract_reported_failed_attempts(message: str) -> List[str]:
    """Deterministically extract troubleshooting steps the customer states they tried and failed."""
    raw = (message or "").strip()
    if not raw:
        return []
    found: List[str] = []
    seen: set[str] = set()
    for pat in _TRIED_FAILURE_PATTERNS:
        for m in pat.finditer(raw):
            chunk = m.group(1).strip(" .,:;\"'")
            if not chunk or len(chunk) < 4:
                continue
            parts = _SPLIT_ATTEMPTS_RE.split(chunk) if (" and " in chunk.lower() or "," in chunk) else [chunk]
            for part in parts:
                cleaned = " ".join(part.split()).strip(" .,:;\"'")
                cleaned = re.sub(r"^(?:to|both|either)\s+", "", cleaned, flags=re.IGNORECASE).strip()
                if len(cleaned) < 4 or cleaned.lower() in {"this", "that", "it", "them", "anything", "everything"}:
                    continue
                norm = cleaned.lower()
                if norm not in seen:
                    seen.add(norm)
                    found.append(cleaned[:120])
    return found[:5]


_TELUGU_SCRIPT_RE = re.compile(r"[\u0C00-\u0C7F]")
_TENGLISH_WORDS = {
    "naku", "naaku", "cheppu", "cheppandi", "enduku", "ela", "pani",
    "cheyatledu", "cheyyatledu", "vastundi", "ostundi", "ayindi", "avtundi",
    "avvaledu", "kale", "ledu", "raadu", "enti", "emiti", "udaharana",
    "udaaharana", "vivarinchu", "vivarinchandi", "chupinchu", "chupinchandi",
    "inka", "alage", "undi", "unnayi", "namaskaram", "namaste", "dhanyavadalu",
    "telugu", "telugulo", "kanipistundi", "ravatledu", "chesanu", "kani",
}


def detect_response_language(message: str) -> str:
    """Detect whether customer prefers English, Telugu script, or Romanized Telugu (Tenglish)."""
    raw = (message or "").strip()
    if not raw:
        return "english"
    low = raw.lower()
    if re.search(r"\b(?:in|reply\s+in|answer\s+in|explain\s+in)\s+english\b", low):
        return "english"
    if _TELUGU_SCRIPT_RE.search(raw) or re.search(
        r"\b(?:in|reply\s+in|answer\s+in|explain\s+in)\s+telugu\b|\btelugu\s+lo\b|తెలుగు",
        low,
    ):
        return "telugu"
    tokens = set(re.findall(r"[a-z]+", low))
    tenglish_hits = len(tokens & _TENGLISH_WORDS)
    if tenglish_hits >= 2 or (
        tenglish_hits == 1 and any(phrase in low for phrase in ("ante enti", "ante emiti", "ela ", "cheppandi", "vivarinchu", "work avvaledu"))
    ):
        return "tenglish"
    return "english"


def detect_intent_and_diagram(message: str) -> tuple[str, bool]:
    """Identify customer conversational intent and whether a diagram was explicitly requested or fits a flow explanation."""
    low = (message or "").strip().lower()
    explicit_diagram = any(
        kw in low
        for kw in (
            "flowchart",
            "diagram",
            "mermaid",
            "draw a flow",
            "visual flow",
            "architecture diagram",
            "sequence diagram",
            "visualize",
            "visualise",
            "workflow chart",
            "డయాగ్రామ్",
            "ఫ్లోచార్ట్",
            "బొమ్మ",
        )
    )
    if re.match(
        r"^(?:hi+|he+y+|he+l+o+|good\s+(?:morning|afternoon|evening|night)|thanks?(?:\s+you)?|ok(?:ay)?|bye+|namaskaram|namaste|హలో|హాయ్|నమస్కారం|నమస్తే|ధన్యవాదాలు)[!.,?\s]*$",
        low,
    ):
        return "greeting", explicit_diagram
    if any(p in low for p in ("what happened to", "status of my", "any update on", "previous issue", "past ticket", "ticket status", "open ticket", "what did we try", "పాత టికెట్", "టికెట్ స్టేటస్", "గత సమస్య")):
        return "ticket_status", explicit_diagram
    if any(p in low for p in ("service status", "service outage", "system status", "is the server down", "are you down", "current outage", "సర్వర్ డౌన్", "సర్వీస్ స్టేటస్")):
        return "service_status", explicit_diagram
    if any(p in low for p in ("what do you remember", "what is my budget", "my preferences", "what did we talk about", "previous conversation", "నా బడ్జెట్", "ఏమి గుర్తుంది", "గత చాట్")):
        return "memory_recall", explicit_diagram

    # Product purchase / pricing / availability / purchase-link queries (excluding payment errors)
    is_billing_error = any(err in low for err in ("declined", "double charge", "refund", "failed", "error", "cannot log", "can't log", "crash"))
    product_signals = (
        "buy", "cost", "price", "order", "purchase link", "link to order", "link",
        "available", "in stock", "out of stock", "alternatives", "cheaper",
        "second option", "first option", "2nd option", "options", "specs", "specification",
        "release date", "announced", "launch", "iphone", "macbook", "ipad", "pixel", "galaxy", "smartphone", "suggest a phone", "suggest some",
    )
    if not is_billing_error and any(sig in low for sig in product_signals):
        return "product_purchase", explicit_diagram

    if any(
        p in low
        for p in (
            "already tried", "i tried", "didn't work", "did not work",
            "still seeing", "still failing", "still happening", "still stuck",
            "came back", "same issue", "same problem",
            "ఇంకా వస్తుంది", "ఇంకా అలాగే ఉంది", "పని చేయడం లేదు", "పని చేయట్లేదు", "ట్రై చేశాను", "ప్రయత్నించాను కానీ",
            "inka vastundi", "inka alage undi", "pani cheyatledu", "work avvaledu", "try chesanu",
        )
    ):
        return "followup", explicit_diagram

    is_troubleshooting_cue = any(
        err in low
        for err in ("crash", "error", "unable to", "can't", "cannot", "failed", "failing", "not working", "bug", "broken", "stuck", "fix ", "క్రాష్", "ఎర్రర్", "పని చేయడం లేదు", "రావడం లేదు")
    )
    explanation_cues = (
        "explain ", "what is ", "what are ", "what does ", "define ",
        "definition of", "meaning of", "how does ", "why does ",
        "difference between", "tell me about ", "overview of ", "with an example",
        "అంటే ఏమిటి", "వివరించు", "వివరించండి", "అర్థం ఏమిటి", "ఎలా పనిచేస్తుంది", "ఎందుకు", "ఉదాహరణ",
        "ante enti", "ante emiti", "vivarinchu", "vivarinchandi", "ela pani chestundi", "udaharana",
    )
    if any(p in low for p in explanation_cues) and not is_troubleshooting_cue:
        flow_cues = (
            "flow", "lifecycle", "pipeline", "architecture", "sequence",
            "handshake", "step by step", "step-by-step", "end to end",
            "end-to-end", "how does ", "how it works", "ఎలా పనిచేస్తుంది", "దశలు", "ఫ్లో", "ela pani chestundi",
        )
        # Include diagrams automatically for structural/flow explanations (e.g. OAuth/webhook lifecycle)
        structural_topic = any(
            topic in low
            for topic in ("oauth", "webhook", "proxy", "auth", "login", "pkce", "session", "token", "pipeline", "architecture", "workflow", "lifecycle", "handshake", "tls", "dns", "memory", "ఓఆత్", "వెబ్‌హుక్", "లాగిన్", "టోకెన్")
        )
        wants_diagram = explicit_diagram or (any(fc in low for fc in flow_cues) and structural_topic)
        return "explanation", wants_diagram

    if any(p in low for p in ("unacceptable", "ridiculous", "fed up", "cancel my account", "supervisor", "human agent")):
        return "dissatisfaction", explicit_diagram
    return "troubleshooting", explicit_diagram


class IssueClassification(BaseModel):
    category: IssueCategory
    confidence: float = Field(ge=0.0, le=1.0)
    matched_signals: List[str] = Field(default_factory=list)
    escalation_suggested: bool = False
    sentiment: str = "neutral"
    frustration_level: str = "calm"
    frustration_signals: List[str] = Field(default_factory=list)
    technical_level: str = "balanced"
    detail_preference: str = "balanced"
    intent: str = "troubleshooting"
    wants_diagram: bool = False
    detected_environment: Dict[str, str] = Field(default_factory=dict)
    explicit_customer_facts: Dict[str, str] = Field(default_factory=dict)
    reported_failed_attempts: List[str] = Field(default_factory=list)
    detected_language: str = "english"


class IssueClassifier:
    """Deterministic, extensible keyword-and-signal classifier with environment & frustration tracking."""

    def __init__(self, extra_keywords: Dict[IssueCategory, List[str]] | None = None):
        self._keywords: Dict[IssueCategory, List[str]] = {
            cat: list(words) for cat, words in _CATEGORY_KEYWORDS.items()
        }
        if extra_keywords:
            for cat, words in extra_keywords.items():
                self._keywords.setdefault(cat, []).extend(words)

    def classify(self, message: str, *, prior_failures_count: int = 0) -> IssueClassification:
        text = (message or "").lower()
        scores: Dict[IssueCategory, int] = {}
        matches: Dict[IssueCategory, List[str]] = {}

        for category, keywords in self._keywords.items():
            hit_list = [kw for kw in keywords if kw in text]
            if hit_list:
                scores[category] = len(hit_list)
                matches[category] = hit_list

        sentiment, frustration_level, frustration_signals = detect_sentiment_and_frustration(
            message, prior_failures_count=prior_failures_count
        )
        tech_level, detail_pref = detect_communication_style(message, sentiment=sentiment)
        intent, wants_diagram = detect_intent_and_diagram(message)
        detected_env = extract_environment(message)
        explicit_facts = extract_customer_facts(message)
        reported_failures = extract_reported_failed_attempts(message)
        detected_language = detect_response_language(message)
        escalation = any(sig in text for sig in _ESCALATION_SIGNALS) or frustration_level == "critical"

        if not scores:
            return IssueClassification(
                category=IssueCategory.GENERAL_INQUIRY,
                confidence=0.45,
                matched_signals=[],
                escalation_suggested=escalation,
                sentiment=sentiment,
                frustration_level=frustration_level,
                frustration_signals=frustration_signals,
                technical_level=tech_level,
                detail_preference=detail_pref,
                intent=intent,
                wants_diagram=wants_diagram,
                detected_environment=detected_env,
                explicit_customer_facts=explicit_facts,
                reported_failed_attempts=reported_failures,
                detected_language=detected_language,
            )

        best_category = max(scores, key=lambda c: scores[c])
        best_count = scores[best_category]
        confidence = min(0.95, 0.55 + 0.12 * best_count)
        return IssueClassification(
            category=best_category,
            confidence=round(confidence, 2),
            matched_signals=matches[best_category],
            escalation_suggested=escalation,
            sentiment=sentiment,
            frustration_level=frustration_level,
            frustration_signals=frustration_signals,
            technical_level=tech_level,
            detail_preference=detail_pref,
            intent=intent,
            wants_diagram=wants_diagram,
            detected_environment=detected_env,
            explicit_customer_facts=explicit_facts,
            reported_failed_attempts=reported_failures,
            detected_language=detected_language,
        )
