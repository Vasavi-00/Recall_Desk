"""Issue Fingerprinting Engine for deterministic normalization and semantic similarity."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional

from app.agents.issue_classifier import IssueClassifier, extract_environment
from app.resolution_dna.models import IssueFingerprint

_SYMPTOM_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("unexpected_application_termination", (r"\bcrash(?:ing|es|ed)?\b", r"\bkeeps?\s+closing\b", r"\bcloses?\s+(?:whenever|every time|on launch|unexpectedly|automatically)\b", r"\bforce\s+close", r"\bterminat(?:e|ed|es|ing)\b")),
    ("login_credentials_rejected", (r"\binvalid\s+(?:password|credentials|login)\b", r"\bwrong\s+password\b", r"\bcannot\s+log\s*in\b", r"\bunable\s+to\s+log\s*in\b", r"\bcan'?t\s+log\s*in\b", r"\blogin\s+(?:problem|issue|fail(?:ed|ure|ing)?)\b")),
    ("otp_or_verification_missing", (r"\botp\b", r"\bverification\s+code\b", r"\b2fa\b", r"\bmfa\b", r"\bcode\s+not\s+received\b")),
    ("oauth_grant_error", (r"\binvalid_grant\b", r"\boauth2?\b", r"\bpkce\b", r"\bredirect_uri\b", r"\btoken\s+exchange\b")),
    ("blank_screen_or_freeze", (r"\bblank\s+screen\b", r"\bwhite\s+screen\b", r"\bfreez(?:e|es|ing)\b", r"\bkeeps?\s+loading\b", r"\bstuck\s+loading\b", r"\bunresponsive\b")),
    ("payment_declined", (r"\bcard\s+(?:payment\s+)?(?:declined|failed)\b", r"\bpayment\s+(?:declined|failed|error)\b", r"\bcheckout\s+fail", r"\btransaction\s+(?:declined|failed)\b")),
    ("duplicate_charge", (r"\bdouble\s+charge", r"\bcharged\s+twice\b", r"\bduplicate\s+charge\b")),
    ("file_export_or_format_error", (r"\bcsv\b", r"\bexport(?:ed|ing)?\b", r"\bexcel\b", r"\bspreadsheet\b", r"\bcorrupt(?:ed)?\s+file\b")),
    ("file_upload_failure", (r"\bupload\b.*\bfail", r"\bfailed\s+to\s+upload\b", r"\bpdf\b.*\b(?:fail|error|stuck)\b")),
    ("network_timeout_or_connection", (r"\btimed?\s*out\b", r"\bconnection\s+(?:refused|reset|dropped|error)\b", r"\bcannot\s+connect\b", r"\bnetwork\s+error\b")),
    ("sync_failure", (r"\bsync\b.*\b(?:fail|stuck|error|broken)\b", r"\bnot\s+syncing\b")),
    ("package_delivery_delay", (r"\bdelayed\b", r"\bnever\s+arrived\b", r"\blost\s+package\b", r"\btracking\s+stuck\b")),
]

_TRIGGER_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("application_startup", (r"\bwhenever\s+i\s+open\b", r"\bon\s+startup\b", r"\bon\s+launch\b", r"\bat\s+startup\b", r"\bwhen\s+opening\b")),
    ("after_update", (r"\bafter\s+(?:an?\s+|the\s+)?(?:recent\s+|latest\s+)?update\b", r"\bsince\s+(?:updating|upgrading)\b", r"\bafter\s+version\b")),
    ("on_login", (r"\bwhen\s+trying\s+to\s+log\s*in\b", r"\bduring\s+login\b", r"\bon\s+sign\s*in\b")),
    ("at_checkout", (r"\bat\s+checkout\b", r"\bduring\s+checkout\b", r"\bwhen\s+paying\b")),
    ("on_file_upload", (r"\bwhen\s+uploading\b", r"\bduring\s+upload\b")),
    ("on_file_export", (r"\bwhen\s+exporting\b", r"\bopening\s+(?:the\s+)?(?:csv|excel|report)\b")),
    ("on_network_change", (r"\bon\s+(?:company\s+|corporate\s+)?(?:vpn|wifi|proxy)\b", r"\bwhen\s+connected\s+to\s+vpn\b")),
]

_PRODUCT_PATTERNS: list[tuple[str, str]] = [
    (r"\bdesktop\s+app\b|\bdesktop\s+application\b", "desktop_app"),
    (r"\bmobile\s+app\b|\bios\s+app\b|\bandroid\s+app\b", "mobile_app"),
    (r"\bbilling\s+portal\b|\bcheckout\b|\bpayment\s+page\b", "billing_checkout"),
    (r"\boauth2?\b|\bsso\b|\bauth\s+server\b", "authentication_service"),
    (r"\bcsv\b|\bexcel\b|\breport\s+export\b", "reporting_export"),
    (r"\bpdf\b|\buploader\b", "document_uploader"),
    (r"\bapplication\b|\bapp\b", "application"),
    (r"\bdashboard\b|\bwebsite\b|\bportal\b|\baccount\b", "web_portal"),
]

_NETWORK_PATTERNS: list[tuple[str, str]] = [
    (r"\bvpn\b", "VPN"),
    (r"\bproxy\b|\bfirewall\b", "Corporate Proxy/Firewall"),
    (r"\bwi-?fi\b", "Wi-Fi"),
    (r"\bmobile\s+data\b|\bcellular\b|\b4g\b|\b5g\b", "Cellular"),
    (r"\boffline\b|\bno\s+internet\b", "Offline/Disrupted"),
]

_ERROR_CODE_RE = re.compile(
    r"\b(?:HTTP\s*(?:4\d{2}|5\d{2})|401|403|404|429|500|502|503|504|invalid_grant|ERR_[A-Z0-9_]+|0x[0-9A-Fa-f]{4,})\b"
)
_VERSION_RE = re.compile(r"\b(?:v|version\s*)(\d+\.\d+(?:\.\d+)?)\b", re.IGNORECASE)

_STOP_WORDS = {
    "the", "a", "an", "to", "for", "of", "and", "or", "in", "on", "with", "my",
    "i", "is", "it", "this", "that", "am", "was", "are", "be", "have", "has",
    "cannot", "cant", "can", "not", "unable", "whenever", "every", "time", "please",
    "help", "still", "again", "keeps", "keep",
}


class IssueFingerprinter:
    """Extracts structured, normalized issue fingerprints for recurrence & similarity checks."""

    def __init__(self, classifier: IssueClassifier | None = None):
        self._classifier = classifier or IssueClassifier()

    def extract_fingerprint(
        self,
        message: str,
        *,
        stored_environment: Optional[Dict[str, str]] = None,
        issue_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
    ) -> IssueFingerprint:
        raw = (message or "").strip()
        low = raw.lower()
        classification = self._classifier.classify(raw)

        # Symptoms
        symptoms: List[str] = []
        for sym_name, patterns in _SYMPTOM_RULES:
            if any(re.search(pat, low) for pat in patterns):
                symptoms.append(sym_name)

        # Fine-tune issue_category for explicit crashes while keeping classifier compatibility
        issue_category = classification.category.value
        if "unexpected_application_termination" in symptoms:
            issue_category = "application_crash"

        # Trigger
        trigger_condition: Optional[str] = None
        for trig_name, patterns in _TRIGGER_RULES:
            if any(re.search(pat, low) for pat in patterns):
                trigger_condition = trig_name
                break

        # Product/App
        product_app: Optional[str] = None
        for pat, prod_name in _PRODUCT_PATTERNS:
            if re.search(pat, low):
                product_app = prod_name
                break

        # Error codes
        error_codes = sorted({m.group(0).strip() for m in _ERROR_CODE_RE.finditer(raw)})

        # Environment (merged with stored environment, preferring current message attributes)
        env: Dict[str, str] = dict(stored_environment or {})
        env.update(extract_environment(raw))
        ver_match = _VERSION_RE.search(raw)
        if ver_match:
            env["app_version"] = ver_match.group(1)
        for pat, net_label in _NETWORK_PATTERNS:
            if re.search(pat, low):
                env["network"] = net_label
                break

        # Frequency
        if any(p in low for p in ("fourth time", "third time", "every time", "always", "keeps ", "repeatedly", "persistent")):
            frequency = "recurring"
        elif any(p in low for p in ("again", "returned", "came back", "second time", "twice")):
            frequency = "recurring"
        elif any(p in low for p in ("sometimes", "intermittent", "occasionally")):
            frequency = "intermittent"
        elif any(p in low for p in ("won't stop", "all day", "continuously")):
            frequency = "persistent"
        else:
            frequency = "single"

        # Severity
        if classification.frustration_level == "critical" or any(w in low for w in ("urgent", "outage", "production down", "locked out", "charged twice")):
            severity = "critical"
        elif "unexpected_application_termination" in symptoms or classification.frustration_level == "frustrated" or issue_category in {"payment", "authentication"}:
            severity = "high"
        elif issue_category == "general_inquiry":
            severity = "low"
        else:
            severity = "medium"

        # Canonical primary issue label
        if symptoms:
            primary_issue = symptoms[0]
        elif error_codes:
            primary_issue = f"{issue_category}:{error_codes[0].lower()}"
        else:
            tokens = [t for t in re.findall(r"[a-z0-9]+", low) if t not in _STOP_WORDS and len(t) > 2]
            primary_issue = "_".join(tokens[:4]) if tokens else issue_category

        canonical_payload = "|".join(
            [
                issue_category,
                primary_issue,
                ",".join(sorted(symptoms)),
                ",".join(error_codes),
                product_app or "",
                trigger_condition or "",
            ]
        )
        fingerprint_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()[:24]

        return IssueFingerprint(
            issue_id=issue_id,
            conversation_id=conversation_id,
            issue_category=issue_category,
            primary_issue=primary_issue,
            product_app=product_app,
            symptoms=symptoms,
            error_codes=error_codes,
            environment=env,
            trigger_condition=trigger_condition,
            frequency=frequency,
            severity=severity,
            fingerprint_hash=fingerprint_hash,
        )


def compute_fingerprint_similarity(
    fp_a: IssueFingerprint,
    fp_b: IssueFingerprint,
) -> tuple[float, List[str]]:
    """
    Compute multi-signal similarity in [0.0, 1.0] plus matching evidence strings.
    Guards against false merges when wording is similar but symptoms, product,
    error codes, or triggers conflict.
    """
    if fp_a.fingerprint_hash == fp_b.fingerprint_hash:
        return 1.0, [f"Exact fingerprint match ({fp_a.primary_issue})"]

    evidence: List[str] = []
    score = 0.0

    # 1. Symptoms (strongest semantic signal: weight 0.40)
    sym_a = set(fp_a.symptoms)
    sym_b = set(fp_b.symptoms)
    if sym_a and sym_b:
        sym_overlap = sym_a & sym_b
        if sym_overlap:
            jaccard = len(sym_overlap) / len(sym_a | sym_b)
            score += 0.40 * jaccard
            evidence.append(f"Matching symptoms: {', '.join(sorted(sym_overlap))}")
        else:
            # Distinct identified symptoms strongly indicate different underlying bugs
            score -= 0.18

    # 2. Error codes (weight 0.25)
    err_a = {e.lower() for e in fp_a.error_codes}
    err_b = {e.lower() for e in fp_b.error_codes}
    if err_a and err_b:
        err_overlap = err_a & err_b
        if err_overlap:
            score += 0.25
            evidence.append(f"Matching error code(s): {', '.join(sorted(err_overlap))}")
        else:
            score -= 0.15

    # 3. Category & Primary issue (weight 0.20)
    if fp_a.issue_category == fp_b.issue_category:
        score += 0.12
        evidence.append(f"Same category: {fp_a.issue_category}")
        if fp_a.primary_issue == fp_b.primary_issue:
            score += 0.08
    else:
        # Compatible crash vs technical_error pair still gets small partial credit
        if {fp_a.issue_category, fp_b.issue_category} == {"application_crash", "technical_error"}:
            score += 0.05
        else:
            score -= 0.10

    # 4. Trigger & Product/App (weight 0.15)
    if fp_a.trigger_condition and fp_b.trigger_condition:
        if fp_a.trigger_condition == fp_b.trigger_condition:
            score += 0.10
            evidence.append(f"Same trigger: {fp_a.trigger_condition}")
        else:
            score -= 0.08

    if fp_a.product_app and fp_b.product_app:
        if fp_a.product_app == fp_b.product_app:
            score += 0.05
            evidence.append(f"Same product/component: {fp_a.product_app}")
        elif "export" in fp_a.product_app or "export" in fp_b.product_app:
            score -= 0.15

    # 5. Environment match bonus (does not merge different bugs alone)
    env_a = fp_a.environment or {}
    env_b = fp_b.environment or {}
    shared_env = [k for k in ("os", "browser", "device") if env_a.get(k) and env_b.get(k) and env_a[k].lower() == env_b[k].lower()]
    if shared_env and score > 0.20:
        score += 0.05
        evidence.append(f"Shared environment ({', '.join(f'{k}={env_a[k]}' for k in shared_env)})")

    bounded = round(max(0.0, min(1.0, score)), 4)
    return bounded, evidence
