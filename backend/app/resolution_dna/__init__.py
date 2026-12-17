"""Resolution DNA intelligence package for RecallDesk."""

from app.resolution_dna.fingerprinter import IssueFingerprinter, compute_fingerprint_similarity
from app.resolution_dna.history_tracker import TroubleshootingHistoryTracker
from app.resolution_dna.knowledge import ResolutionKnowledgeEngine
from app.resolution_dna.manager import ResolutionDNAManager
from app.resolution_dna.models import (
    AttemptOutcomeState,
    EpistemicStatus,
    FailurePatternReport,
    IssueFingerprint,
    NextBestActionRecommendation,
    PatternInsight,
    RecurrenceClassification,
    RecurrenceMatch,
    ResolutionDNAAnalysis,
    ResolutionDNADashboardResponse,
    TroubleshootingAttemptRecord,
)
from app.resolution_dna.patterns import FailurePatternAnalyzer
from app.resolution_dna.recommender import NextBestActionRecommender
from app.resolution_dna.recurrence import RecurrenceDetector

__all__ = [
    "AttemptOutcomeState",
    "EpistemicStatus",
    "FailurePatternAnalyzer",
    "FailurePatternReport",
    "IssueFingerprint",
    "IssueFingerprinter",
    "NextBestActionRecommendation",
    "NextBestActionRecommender",
    "PatternInsight",
    "RecurrenceClassification",
    "RecurrenceDetector",
    "RecurrenceMatch",
    "ResolutionDNAAnalysis",
    "ResolutionDNADashboardResponse",
    "ResolutionDNAManager",
    "ResolutionKnowledgeEngine",
    "TroubleshootingAttemptRecord",
    "TroubleshootingHistoryTracker",
    "compute_fingerprint_similarity",
]
