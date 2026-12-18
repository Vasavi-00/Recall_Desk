import React from "react";
import { ArrowLeft, FileText, ShieldCheck } from "lucide-react";

function LegalLayout({ title, updated, icon: Icon, otherLabel, onNavigateOther, onBack, children }) {
  return (
    <div style={{ minHeight: "100vh", background: "var(--bg)", color: "var(--text)", display: "flex", flexDirection: "column" }}>
      <header className="landing-nav">
        <div className="landing-nav-inner">
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={onBack}>
              <ArrowLeft size={14} /> Back to RecallDesk
            </button>
            <strong style={{ fontSize: "1rem" }}>RecallDesk</strong>
          </div>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onNavigateOther}>
            {otherLabel}
          </button>
        </div>
      </header>

      <main className="section-container" style={{ maxWidth: 820, flex: 1 }}>
        <div className="card" style={{ padding: "28px 32px", display: "grid", gap: 20 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 12, paddingBottom: 16, borderBottom: "1px solid var(--border)" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <div className="brand-icon" style={{ width: 34, height: 34 }}>
                <Icon size={17} />
              </div>
              <div>
                <h1 style={{ fontSize: "1.55rem", lineHeight: 1.2 }}>{title}</h1>
                <div style={{ fontSize: "0.8rem", color: "var(--text-secondary)", marginTop: 3 }}>
                  Last updated: {updated}
                </div>
              </div>
            </div>
          </div>

          <div style={{ display: "grid", gap: 18, fontSize: "0.93rem", lineHeight: 1.7, color: "var(--text-secondary)" }}>
            {children}
          </div>
        </div>
      </main>
    </div>
  );
}

function Section({ heading, children }) {
  return (
    <section style={{ display: "grid", gap: 6 }}>
      <h2 style={{ fontSize: "1.05rem", fontWeight: 700, color: "var(--text)" }}>{heading}</h2>
      <div>{children}</div>
    </section>
  );
}

export function PrivacyPolicyPage({ onBack, onOpenTerms }) {
  return (
    <LegalLayout
      title="Privacy Policy"
      updated="December 18, 2026"
      icon={ShieldCheck}
      otherLabel="Terms & Conditions"
      onNavigateOther={onOpenTerms}
      onBack={onBack}
    >
      <Section heading="1. Data We Collect">
        RecallDesk stores account profile fields you submit during registration or sign-in (full name, email address, hashed password credentials), support conversation messages, issue outcomes submitted through feedback controls, customer environment details shared during troubleshooting (such as operating system, browser, and device type), and files or log snippets you choose to attach.
      </Section>

      <Section heading="2. Per-Customer Isolated Memory">
        Support memories are stored inside dedicated per-customer Hindsight memory banks keyed strictly to your authenticated customer identifier. Queries for one customer bank do not retrieve memories belonging to other customers, and cross-customer records are filtered before response generation.
      </Section>

      <Section heading="3. How Information Is Used">
        Your history and Knowledge Base context are assembled to diagnose reported issues, avoid repeating troubleshooting steps you previously marked as failed, track verified resolution outcomes, and generate grounded diagnostic steps through configured inference providers (Groq) and persistent memory services (Hindsight).
      </Section>

      <Section heading="4. Credentials, Storage & Access Controls">
        Authentication tokens are signed using HS256 JWT secrets, passwords are salted and hashed with scrypt, and customer-facing endpoints verify account ownership on every request. Secrets such as API keys are redacted prior to prompt assembly and persistence.
      </Section>

      <Section heading="5. Retention, Export & Deletion">
        You can inspect, export, or request deletion of your customer support data directly from the Settings page inside your RecallDesk account. Closing or deleting an account removes active access and purges associated customer memory data according to workspace retention settings.
      </Section>

      <Section heading="6. Analytics & Tracking">
        RecallDesk does not sell personal information, serve third-party advertising trackers, or fabricate telemetry. Administrative analytics views aggregate database rows recorded within the workspace.
      </Section>
    </LegalLayout>
  );
}

export function TermsConditionsPage({ onBack, onOpenPrivacy }) {
  return (
    <LegalLayout
      title="Terms and Conditions"
      updated="December 18, 2026"
      icon={FileText}
      otherLabel="Privacy Policy"
      onNavigateOther={onOpenPrivacy}
      onBack={onBack}
    >
      <Section heading="1. Service Scope">
        RecallDesk provides a customer support and diagnostic workspace combining ticket history, Knowledge Base retrieval, verified troubleshooting outcome tracking, and automated response drafting.
      </Section>

      <Section heading="2. Account Responsibilities">
        Users are responsible for safeguarding login credentials, limiting file and log attachments to data authorized for troubleshooting, and ensuring any organization Knowledge Base playbooks uploaded by administrators are accurate for their products.
      </Section>

      <Section heading="3. Diagnostic Recommendations">
        Troubleshooting steps generated by RecallDesk are grounded in your verified history and uploaded Knowledge Base documents where available, but should still be reviewed before making irreversible system, database, or production configuration changes. Confirming whether a step worked or failed helps keep future recommendations accurate.
      </Section>

      <Section heading="4. Acceptable Use">
        You agree not to attempt cross-customer data access, bypass authentication or rate limits, inject malicious instructions into support inputs, or upload content that violates applicable law or third-party rights.
      </Section>

      <Section heading="5. Availability & Changes">
        External model inference (Groq) and persistent memory services (Hindsight) are subject to third-party API availability and rate limits. RecallDesk may update workspace features, Knowledge Base workflows, and these terms as the platform evolves, with the latest revision date displayed at the top of this page.
      </Section>
    </LegalLayout>
  );
}
