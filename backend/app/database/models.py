"""Versioned relational schema migrations for RecallDesk."""

from __future__ import annotations

MIGRATION_001_STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        full_name TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'customer',
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_users_email ON users (email);",
    """
    CREATE TABLE IF NOT EXISTS customer_profiles (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL UNIQUE,
        full_name TEXT NOT NULL,
        email TEXT NOT NULL,
        bank_id TEXT NOT NULL UNIQUE,
        tier TEXT NOT NULL DEFAULT 'standard',
        preferences_json TEXT NOT NULL DEFAULT '{}',
        constraints_json TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_customer_profiles_bank_id ON customer_profiles (bank_id);",
    """
    CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        title TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open',
        issue_category TEXT NOT NULL DEFAULT 'general_inquiry',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        closed_at TEXT,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_conversations_customer_updated ON conversations (customer_id, updated_at);",
    "CREATE INDEX IF NOT EXISTS idx_conversations_category ON conversations (issue_category);",
    """
    CREATE TABLE IF NOT EXISTS issues (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        title TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'general_inquiry',
        status TEXT NOT NULL DEFAULT 'open',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        resolved_at TEXT,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE,
        FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_issues_customer_status ON issues (customer_id, status);",
    "CREATE INDEX IF NOT EXISTS idx_issues_category ON issues (category);",
    """
    CREATE TABLE IF NOT EXISTS messages (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        customer_id TEXT NOT NULL,
        sender_type TEXT NOT NULL,
        content TEXT NOT NULL,
        issue_category TEXT,
        metadata_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL,
        FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_messages_conversation_created ON messages (conversation_id, created_at);",
    """
    CREATE TABLE IF NOT EXISTS recommendations (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL,
        issue_id TEXT NOT NULL,
        customer_id TEXT NOT NULL,
        message_id TEXT NOT NULL,
        recommended_action TEXT NOT NULL,
        reason TEXT NOT NULL,
        blocked_failed_json TEXT NOT NULL DEFAULT '[]',
        confidence TEXT NOT NULL DEFAULT 'medium',
        clarification_required INTEGER NOT NULL DEFAULT 0,
        prevented_repeat_failure INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'ai_suggested',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE,
        FOREIGN KEY (issue_id) REFERENCES issues (id) ON DELETE CASCADE,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE,
        FOREIGN KEY (message_id) REFERENCES messages (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_recommendations_customer_status ON recommendations (customer_id, status);",
    "CREATE INDEX IF NOT EXISTS idx_recommendations_conversation ON recommendations (conversation_id);",
    """
    CREATE TABLE IF NOT EXISTS feedback_events (
        id TEXT PRIMARY KEY,
        recommendation_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        issue_id TEXT NOT NULL,
        customer_id TEXT NOT NULL,
        outcome TEXT NOT NULL,
        customer_statement TEXT,
        idempotency_key TEXT UNIQUE,
        created_at TEXT NOT NULL,
        FOREIGN KEY (recommendation_id) REFERENCES recommendations (id) ON DELETE CASCADE,
        FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE,
        FOREIGN KEY (issue_id) REFERENCES issues (id) ON DELETE CASCADE,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_feedback_rec_outcome ON feedback_events (recommendation_id, outcome);",
    """
    CREATE TABLE IF NOT EXISTS verified_outcomes (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        issue_id TEXT NOT NULL,
        recommendation_id TEXT NOT NULL UNIQUE,
        solution_text TEXT NOT NULL,
        outcome_status TEXT NOT NULL,
        evidence_source TEXT NOT NULL DEFAULT 'customer_feedback',
        customer_statement TEXT,
        verified_at TEXT NOT NULL,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE,
        FOREIGN KEY (issue_id) REFERENCES issues (id) ON DELETE CASCADE,
        FOREIGN KEY (recommendation_id) REFERENCES recommendations (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_verified_outcomes_customer_status ON verified_outcomes (customer_id, outcome_status);",
    """
    CREATE TABLE IF NOT EXISTS audit_events (
        id TEXT PRIMARY KEY,
        actor_user_id TEXT,
        customer_id TEXT,
        event_type TEXT NOT NULL,
        resource_type TEXT NOT NULL,
        resource_id TEXT,
        detail_json TEXT NOT NULL DEFAULT '{}',
        request_id TEXT,
        created_at TEXT NOT NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_audit_events_created ON audit_events (created_at);",
]

MIGRATION_002_STATEMENTS: list[str] = [
    "ALTER TABLE customer_profiles ADD COLUMN is_archived INTEGER NOT NULL DEFAULT 0;",
    """
    CREATE TABLE IF NOT EXISTS workspace_settings (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
]

MIGRATION_003_RESOLUTION_DNA: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS issue_fingerprints (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        issue_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        issue_category TEXT NOT NULL,
        primary_issue TEXT NOT NULL,
        product_app TEXT,
        symptoms_json TEXT NOT NULL DEFAULT '[]',
        error_codes_json TEXT NOT NULL DEFAULT '[]',
        environment_json TEXT NOT NULL DEFAULT '{}',
        trigger_condition TEXT,
        frequency TEXT NOT NULL DEFAULT 'single',
        severity TEXT NOT NULL DEFAULT 'medium',
        fingerprint_hash TEXT NOT NULL,
        occurrence_count INTEGER NOT NULL DEFAULT 1,
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE,
        FOREIGN KEY (issue_id) REFERENCES issues (id) ON DELETE CASCADE,
        FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_fp_customer_hash ON issue_fingerprints (customer_id, fingerprint_hash);",
    "CREATE INDEX IF NOT EXISTS idx_fp_customer_issue ON issue_fingerprints (customer_id, issue_id);",
    """
    CREATE TABLE IF NOT EXISTS resolution_attempts (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        issue_id TEXT NOT NULL,
        ticket_id TEXT NOT NULL,
        recommendation_id TEXT UNIQUE,
        fingerprint_id TEXT,
        proposed_solution TEXT NOT NULL,
        actual_action_performed TEXT,
        environment_json TEXT NOT NULL DEFAULT '{}',
        expected_outcome TEXT,
        customer_feedback TEXT,
        outcome_state TEXT NOT NULL DEFAULT 'suggested',
        evidence_json TEXT NOT NULL DEFAULT '[]',
        confidence REAL NOT NULL DEFAULT 0.5,
        risk_level TEXT NOT NULL DEFAULT 'low',
        requires_confirmation INTEGER NOT NULL DEFAULT 0,
        issue_returned INTEGER NOT NULL DEFAULT 0,
        superseded_by TEXT,
        idempotency_key TEXT UNIQUE,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE,
        FOREIGN KEY (issue_id) REFERENCES issues (id) ON DELETE CASCADE,
        FOREIGN KEY (ticket_id) REFERENCES conversations (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_ra_customer_outcome ON resolution_attempts (customer_id, outcome_state);",
    "CREATE INDEX IF NOT EXISTS idx_ra_issue_created ON resolution_attempts (issue_id, created_at);",
    """
    CREATE TABLE IF NOT EXISTS issue_links (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        source_issue_id TEXT NOT NULL,
        target_issue_id TEXT NOT NULL,
        classification TEXT NOT NULL,
        confidence REAL NOT NULL DEFAULT 0.0,
        evidence_json TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL,
        UNIQUE (customer_id, source_issue_id, target_issue_id, classification),
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE,
        FOREIGN KEY (source_issue_id) REFERENCES issues (id) ON DELETE CASCADE,
        FOREIGN KEY (target_issue_id) REFERENCES issues (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_links_customer ON issue_links (customer_id, created_at);",
    """
    CREATE TABLE IF NOT EXISTS resolution_patterns (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        fingerprint_hash TEXT NOT NULL,
        pattern_type TEXT NOT NULL,
        epistemic_status TEXT NOT NULL,
        summary TEXT NOT NULL,
        evidence_json TEXT NOT NULL DEFAULT '[]',
        occurrence_count INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        UNIQUE (customer_id, fingerprint_hash, pattern_type, summary),
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_patterns_customer ON resolution_patterns (customer_id, updated_at);",
]

MIGRATION_004_INTELLIGENCE_PLATFORM: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS promises (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        conversation_id TEXT,
        issue_id TEXT,
        promise_text TEXT NOT NULL,
        responsible_team TEXT NOT NULL DEFAULT 'Customer Support',
        responsible_owner TEXT,
        status TEXT NOT NULL DEFAULT 'PENDING',
        due_at TEXT,
        fulfillment_evidence TEXT,
        confirmed_by_actor INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_promises_customer_status ON promises (customer_id, status);",
    """
    CREATE TABLE IF NOT EXISTS escalations (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        conversation_id TEXT NOT NULL,
        issue_id TEXT,
        status TEXT NOT NULL DEFAULT 'OPEN',
        priority TEXT NOT NULL DEFAULT 'high',
        frustration_debt_score REAL NOT NULL DEFAULT 0.0,
        assigned_agent_name TEXT,
        handoff_package_json TEXT NOT NULL DEFAULT '{}',
        reason TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE,
        FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_escalations_customer_status ON escalations (customer_id, status);",
    """
    CREATE TABLE IF NOT EXISTS memory_truth_records (
        id TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        subject_key TEXT NOT NULL,
        fact_text TEXT NOT NULL,
        truth_status TEXT NOT NULL DEFAULT 'customer_reported',
        source TEXT NOT NULL DEFAULT 'customer_statement',
        confidence REAL NOT NULL DEFAULT 0.75,
        evidence_ref TEXT,
        conflicts_with_id TEXT,
        stale_after_days INTEGER NOT NULL DEFAULT 90,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_truth_customer_key ON memory_truth_records (customer_id, subject_key, updated_at);",
    """
    CREATE TABLE IF NOT EXISTS knowledge_articles (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'general_inquiry',
        product_version TEXT,
        symptom_keywords_json TEXT NOT NULL DEFAULT '[]',
        steps_json TEXT NOT NULL DEFAULT '[]',
        summary TEXT NOT NULL DEFAULT '',
        verified_count INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS realtime_events_log (
        id TEXT PRIMARY KEY,
        event_type TEXT NOT NULL,
        customer_id TEXT,
        conversation_id TEXT,
        payload_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_rt_events_customer_created ON realtime_events_log (customer_id, created_at);",
]

MIGRATION_005_CHAT_IDEMPOTENCY = [
    """
    CREATE TABLE IF NOT EXISTS chat_idempotency_keys (
        idempotency_key TEXT PRIMARY KEY,
        customer_id TEXT NOT NULL,
        response_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (customer_id) REFERENCES customer_profiles (id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_chat_idem_customer ON chat_idempotency_keys (customer_id, created_at);",
]

MIGRATIONS: list[tuple[str, list[str]]] = [
    ("001_initial_schema", MIGRATION_001_STATEMENTS),
    ("002_customer_archive_and_settings", MIGRATION_002_STATEMENTS),
    ("003_resolution_dna", MIGRATION_003_RESOLUTION_DNA),
    ("004_intelligence_platform", MIGRATION_004_INTELLIGENCE_PLATFORM),
    ("005_chat_idempotency", MIGRATION_005_CHAT_IDEMPOTENCY),
]
