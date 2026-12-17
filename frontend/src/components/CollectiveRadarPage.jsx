import React, { useEffect, useState } from "react";
import { Globe, Radar, AlertTriangle, CheckCircle2, RefreshCw, Shield } from "lucide-react";
import { api } from "../api/client";
import { useToast } from "../context/ToastContext";

export default function CollectiveRadarPage() {
  const [collective, setCollective] = useState(null);
  const [radar, setRadar] = useState(null);
  const [loading, setLoading] = useState(true);
  const { addToast } = useToast();

  const load = async () => {
    setLoading(true);
    try {
      const [colRes, radRes] = await Promise.all([
        api.getCollectiveIntelligence(),
        api.getProactiveRadar(),
      ]);
      setCollective(colRes);
      setRadar(radRes);
    } catch (err) {
      addToast(err.message || "Failed to load collective intelligence", "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="stack-lg">
      <div className="page-actions-bar">
        <div>
          <h2 className="section-title">Collective Intelligence &amp; Proactive Problem Radar</h2>
          <p className="muted">
            Privacy-preserving cross-customer resolution clusters and early-warning anomaly spikes computed from verified outcomes.
          </p>
        </div>
        <button type="button" className="btn-secondary" onClick={load}>
          <RefreshCw size={14} /> Refresh Intelligence
        </button>
      </div>

      {loading ? (
        <div className="card empty-state">Analyzing anonymized patterns and active spikes...</div>
      ) : (
        <div className="grid-2-col">
          <div className="card">
            <div className="card-header">
              <div className="row-center">
                <Radar size={16} />
                <span>Proactive Problem Radar ({radar?.alerts?.length || 0} alerts)</span>
              </div>
              <span className="badge badge-accent">48h cluster scan</span>
            </div>
            <p className="text-xs muted" style={{ marginBottom: 12 }}>
              {radar?.summary?.disclaimer || "Flags issue categories with rising multi-customer volume or repeated failures."}
            </p>
            {(!radar?.alerts || radar.alerts.length === 0) ? (
              <div className="empty-state">
                <CheckCircle2 size={20} style={{ marginBottom: 6 }} />
                <div>No active incident spikes detected in internal ticket records.</div>
              </div>
            ) : (
              <div className="stack-md">
                {radar.alerts.map((alert, idx) => (
                  <div key={alert.id || idx} className="subcard">
                    <div className="row-between">
                      <strong>{alert.title}</strong>
                      <span className={`badge ${alert.severity === "critical" || alert.severity === "high" ? "badge-error" : "badge-warning"}`}>
                        {alert.severity?.toUpperCase()}
                      </span>
                    </div>
                    <p className="text-sm" style={{ marginTop: 6 }}>{alert.evidence}</p>
                    <div className="text-xs muted" style={{ marginTop: 6 }}>
                      Affected customers: {alert.affected_customers ?? 0} &middot; Incidents: {alert.incident_volume ?? 0} &middot; Failed attempts: {alert.failed_attempts ?? 0}
                    </div>
                    {alert.recommended_investigation && (
                      <div className="subcard-muted text-xs" style={{ marginTop: 8 }}>
                        <strong>Recommended Ops Action:</strong> {alert.recommended_investigation}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card">
            <div className="card-header">
              <div className="row-center">
                <Globe size={16} />
                <span>Collective Intelligence Patterns ({collective?.total_clusters || 0})</span>
              </div>
              <span className="badge badge-success">
                <Shield size={11} style={{ marginRight: 4 }} /> PII Stripped
              </span>
            </div>
            <p className="text-xs muted" style={{ marginBottom: 12 }}>
              Aggregated strictly across anonymized issue fingerprints without exposing customer identities or transcripts.
            </p>
            {(!collective?.patterns || collective.patterns.length === 0) ? (
              <div className="empty-state">
                Not enough anonymized multi-customer attempts yet to publish reliable clusters.
              </div>
            ) : (
              <div className="stack-md">
                {collective.patterns.map((pat, idx) => (
                  <div key={pat.fingerprint_hash || idx} className="subcard">
                    <div className="row-between">
                      <strong>{pat.primary_issue?.replace(/_/g, " ") || pat.issue_category}</strong>
                      <span className="badge badge-accent">{pat.incident_volume} incidents</span>
                    </div>
                    <div className="text-xs muted" style={{ marginTop: 6 }}>
                      Category: {pat.issue_category} &middot; Distinct customers: {pat.affected_customers} &middot; Status: {pat.status}
                    </div>
                    {Array.isArray(pat.validated_resolutions) && pat.validated_resolutions.length > 0 && (
                      <div className="text-xs" style={{ marginTop: 6 }}>
                        <strong>Verified fixes:</strong> {pat.validated_resolutions.join("; ")}
                      </div>
                    )}
                    {(pat.outcome_counts?.failed || 0) > 0 && (
                      <div className="text-xs muted" style={{ marginTop: 4 }}>
                        <AlertTriangle size={12} style={{ display: "inline", marginRight: 4 }} />
                        Failed attempts logged: {pat.outcome_counts.failed}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
