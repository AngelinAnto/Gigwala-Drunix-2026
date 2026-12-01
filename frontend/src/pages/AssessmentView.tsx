import React, { useState, useEffect } from 'react';
import { api, Assessment } from '../services/api';
import { BandBadge, GradeBadge, DrunixBadge } from '../components/Badges';
import { PillarBar } from '../components/PillarBar';

export const AssessmentView: React.FC = () => {
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [loading, setLoading] = useState(true);
  const [verifyingDigest, setVerifyingDigest] = useState(false);
  const [digestResult, setDigestResult] = useState<any | null>(null);

  // New assessment trigger state
  const [requesting, setRequesting] = useState(false);
  const [loanAmount, setLoanAmount] = useState('15000');
  const [tenureDays, setTenureDays] = useState('84');

  useEffect(() => {
    loadAssessment();
  }, []);

  const loadAssessment = async () => {
    setLoading(true);
    try {
      const data = await api.getLatestAssessment();
      setAssessment(data);
    } catch (e: any) {
      console.log('No assessment found');
    } finally {
      setLoading(false);
    }
  };

  const handleRunAssessment = async (e: React.FormEvent) => {
    e.preventDefault();
    setRequesting(true);
    setDigestResult(null);
    try {
      const res = await api.requestAssessment(parseFloat(loanAmount), parseInt(tenureDays));
      setAssessment(res);
      loadAssessment();
    } catch (err: any) {
      alert(err.message);
    } finally {
      setRequesting(false);
    }
  };

  const handleVerifyOnChain = async () => {
    if (!assessment) return;
    setVerifyingDigest(true);
    try {
      const res = await api.verifyDrunixDigest(assessment.id);
      setDigestResult(res);
    } catch (err: any) {
      alert(err.message);
    } finally {
      setVerifyingDigest(false);
    }
  };

  if (loading) {
    return (
      <div className="max-w-7xl mx-auto px-4 py-16 text-center text-slate-500">
        <div className="inline-block animate-spin rounded-full h-8 w-8 border-4 border-sky-600 border-t-transparent mb-3"></div>
        <p className="text-sm">Loading assessment records...</p>
      </div>
    );
  }

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
      {/* Page Title & Actions */}
      <div className="flex flex-col sm:flex-row justify-between sm:items-center gap-4">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">Creditworthiness Assessment</h1>
          <p className="text-xs text-slate-500 mt-1">
            Deterministic evaluation from 63 Layer B features, anchored to DRUNIX Blockchain.
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {assessment && (
            <>
              <button
                type="button"
                onClick={() => api.downloadReport(assessment.id, 'evidence').catch((e) => alert(e.message))}
                className="px-3.5 py-2 bg-slate-900 hover:bg-slate-800 text-white rounded-xl text-xs font-semibold shadow-xs flex items-center gap-1.5 cursor-pointer"
              >
                <span>📥</span> Download Evidence Pack PDF
              </button>
              <button
                type="button"
                onClick={() => api.downloadReport(assessment.id, 'why').catch((e) => alert(e.message))}
                className="px-3.5 py-2 bg-sky-50 hover:bg-sky-100 text-sky-700 border border-sky-200 rounded-xl text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
              >
                <span>📘</span> Why Your Grades PDF
              </button>
            </>
          )}
        </div>
      </div>

      {/* Re-calculate or Run Assessment Card */}
      <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-xs">
        <div className="flex justify-between items-center mb-3">
          <h3 className="text-sm font-bold text-slate-800">Recalculate Assessment with Custom Loan Request</h3>
          <span className="text-[11px] text-slate-400">Deterministic Engine v1.1.0</span>
        </div>
        <form onSubmit={handleRunAssessment} className="flex flex-wrap items-end gap-3 text-xs">
          <div className="flex-1 min-w-[160px]">
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Requested Loan (₹)</label>
            <input
              type="number"
              step="1000"
              value={loanAmount}
              onChange={(e) => setLoanAmount(e.target.value)}
              className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
            />
          </div>
          <div className="flex-1 min-w-[160px]">
            <label className="block text-[11px] font-semibold text-slate-600 mb-1">Tenure (Days)</label>
            <select
              value={tenureDays}
              onChange={(e) => setTenureDays(e.target.value)}
              className="w-full px-3 py-1.5 border border-slate-300 rounded-lg bg-white"
            >
              <option value="28">28 Days (4 Weeks)</option>
              <option value="56">56 Days (8 Weeks)</option>
              <option value="84">84 Days (12 Weeks)</option>
              <option value="112">112 Days (16 Weeks)</option>
            </select>
          </div>
          <button
            type="submit"
            disabled={requesting}
            className="px-4 py-2 bg-slate-900 hover:bg-slate-800 text-white rounded-lg font-semibold cursor-pointer"
          >
            {requesting ? 'Computing...' : 'Run Assessment Engine'}
          </button>
        </form>
      </div>

      {assessment ? (
        <div className="space-y-8">
          {/* Headline Score & Two-Axis Grid */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            {/* Index Gauge */}
            <div className="bg-white p-6 rounded-2xl border border-slate-200 shadow-xs text-center flex flex-col justify-center items-center">
              <span className="text-xs font-bold text-slate-400 uppercase tracking-wider mb-2">GigWala Assessment Index</span>
              <div className="relative inline-flex items-center justify-center my-2">
                <div className="w-28 h-28 rounded-full border-8 border-slate-100 flex items-center justify-center">
                  <div className="text-3xl font-black text-slate-900 font-mono">
                    {assessment.gai !== null ? assessment.gai.toFixed(1) : 'None'}
                  </div>
                </div>
              </div>
              <span className="text-xs text-slate-500">Scale: 0 to 100</span>
              <p className="text-[11px] text-slate-400 mt-2 max-w-[200px]">
                Renormalized across verified pillars without guessing missing components
              </p>
            </div>

            {/* Capacity Band Card */}
            <div className="bg-white p-6 rounded-2xl border border-slate-200 shadow-xs flex flex-col justify-between">
              <div>
                <span className="text-xs font-bold text-slate-400 uppercase tracking-wider">Affordability Capacity</span>
                <div className="mt-2">
                  <BandBadge band={assessment.capacity_band} perCapita={assessment.capacity_band_per_capita} />
                </div>
                <div className="mt-4 space-y-2 text-xs">
                  <div className="flex justify-between text-slate-600">
                    <span>Conservative Monthly:</span>
                    <strong className="text-slate-900 font-mono">₹{assessment.conservative_monthly_income?.toLocaleString('en-IN')}</strong>
                  </div>
                  <div className="flex justify-between text-slate-600">
                    <span>Essential Outflows:</span>
                    <strong className="text-slate-900 font-mono">₹{assessment.essential_outflow?.toLocaleString('en-IN')}</strong>
                  </div>
                  <div className="flex justify-between text-slate-600">
                    <span>Disposable Headroom:</span>
                    <strong className="text-slate-900 font-mono">₹{assessment.disposable_income?.toLocaleString('en-IN')}</strong>
                  </div>
                </div>
              </div>
              <div className="mt-4 pt-3 border-t border-slate-100 text-[11px] text-slate-500">
                {assessment.is_sensitive_to_household ? (
                  <span className="text-amber-700 bg-amber-50 px-2 py-0.5 rounded font-semibold">
                    Band Sensitive to Household Attribution (HCES Range Disclosed)
                  </span>
                ) : (
                  <span>Coverage Ratio: {assessment.coverage_ratio?.toFixed(2)}x proposed instalment</span>
                )}
              </div>
            </div>

            {/* Evidence Grade Card */}
            <div className="bg-white p-6 rounded-2xl border border-slate-200 shadow-xs flex flex-col justify-between">
              <div>
                <span className="text-xs font-bold text-slate-400 uppercase tracking-wider">Evidence Quality Grade</span>
                <div className="mt-2">
                  <GradeBadge grade={assessment.evidence_grade} />
                </div>
                <div className="mt-4 space-y-2 text-xs text-slate-600">
                  <p>
                    <strong>Routing Recommendation:</strong>{' '}
                    <span className="text-slate-900 font-mono text-[11px]">
                      {assessment.routing}
                    </span>
                  </p>
                  <p className="text-[11px] leading-relaxed">
                    Evaluated from ratio of independently platform-verified credits against total inflows.
                  </p>
                </div>
              </div>
              <div className="mt-4 pt-3 border-t border-slate-100 text-[11px] text-slate-500 font-mono">
                Observation: 90-day window
              </div>
            </div>
          </div>

          {/* 4 Pillars Bar */}
          <div className="bg-white p-6 rounded-2xl border border-slate-200 shadow-xs space-y-4">
            <h3 className="text-base font-bold text-slate-900">Assessment Pillar Breakdown</h3>
            <PillarBar
              earnings={assessment.earnings_pillar}
              regularity={assessment.regularity_pillar}
              stability={assessment.stability_pillar}
              commitment={assessment.commitment_pillar}
            />
          </div>

          {/* Reason Codes & Factors */}
          <div className="bg-white p-6 rounded-2xl border border-slate-200 shadow-xs space-y-4">
            <h3 className="text-base font-bold text-slate-900">Worker-Readable Assessment Factors</h3>
            <p className="text-xs text-slate-500">Transparent plain-language explanations of your score</p>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {assessment.reason_codes?.map((r, i) => (
                <div
                  key={i}
                  className={`p-3.5 rounded-xl border text-xs flex items-start gap-2.5 ${
                    r.severity === 'POSITIVE'
                      ? 'bg-emerald-50/60 border-emerald-200 text-emerald-950'
                      : (r.severity === 'HIGH_SEVERITY' ? 'bg-rose-50/60 border-rose-200 text-rose-950' : 'bg-amber-50/60 border-amber-200 text-amber-950')
                  }`}
                >
                  <span className="text-sm">
                    {r.severity === 'POSITIVE' ? '✓' : (r.severity === 'HIGH_SEVERITY' ? '✕' : 'ℹ')}
                  </span>
                  <div>
                    <div className="font-bold text-[11px] font-mono opacity-70 mb-0.5">{r.code}</div>
                    <div className="leading-relaxed">{r.worker_text}</div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Income-Linked Repayment & Stress Scenarios */}
          {assessment.repayment_recommendation?.scenarios && (
            <div className="bg-white p-6 rounded-2xl border border-slate-200 shadow-xs space-y-4">
              <div className="flex justify-between items-center">
                <div>
                  <h3 className="text-base font-bold text-slate-900">Income-Linked Repayment & Stress Scenarios</h3>
                  <p className="text-xs text-slate-500">
                    Recommended flexible deduction ({assessment.repayment_recommendation?.deduction_cap_pct * 100}% cap of weekly inflow) across 4 economic scenarios
                  </p>
                </div>
                <span className="text-xs font-mono font-bold text-slate-800 bg-slate-100 px-2.5 py-1 rounded-lg">
                  Base Tenure: {assessment.repayment_recommendation?.base_tenure_weeks} Weeks
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                {assessment.repayment_recommendation.scenarios.map((sc: any, idx: number) => (
                  <div key={idx} className="p-4 rounded-xl border border-slate-200 bg-slate-50/60 text-xs flex flex-col justify-between">
                    <div>
                      <div className="font-bold text-slate-900 mb-1">{sc.name}</div>
                      <div className="text-[11px] text-slate-500 mb-2">Inflow: {(sc.inflow_share * 100).toFixed(0)}%</div>
                    </div>
                    <div>
                      <div className="flex justify-between items-center text-xs py-1 border-t border-slate-200">
                        <span className="text-slate-500">Weeks to Clear:</span>
                        <strong className="text-slate-900 font-mono">
                          {sc.weeks_to_repay !== null ? `${sc.weeks_to_repay} wks` : 'Extension Exceeded'}
                        </strong>
                      </div>
                      <div className="flex justify-between items-center text-xs py-1">
                        <span className="text-slate-500">Status:</span>
                        <span className={`font-semibold ${sc.completed ? 'text-emerald-700' : 'text-rose-700'}`}>
                          {sc.completed ? 'Fully Serviced' : `Shortfall ₹${sc.unpaid_inr}`}
                        </span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* DRUNIX Blockchain Record & Verification Panel */}
          <div className="bg-slate-950 text-slate-100 p-6 sm:p-8 rounded-3xl border border-slate-800 shadow-xl space-y-5">
            <div className="flex flex-col sm:flex-row justify-between sm:items-center gap-4 border-b border-slate-800 pb-4">
              <div>
                <div className="flex items-center gap-2 mb-1 flex-wrap">
                  <DrunixBadge
                    isSimulation={assessment.drunix_status === 'simulated'}
                    status={assessment.drunix_status}
                    txId={assessment.drunix_tx_id}
                    height={assessment.drunix_block_height}
                  />
                  <span className="text-xs font-bold uppercase tracking-wider text-sky-400">
                    DRUNIX AssessmentRegistry
                  </span>
                  <span className="text-[10px] bg-slate-800 text-slate-300 px-2 py-0.5 rounded border border-slate-700">
                    Go Chaincode v1.1.0
                  </span>
                </div>
                <h3 className="text-lg font-bold text-white">Tamper-Evident Assessment Anchor</h3>
                {assessment.drunix_status === 'failed' && (
                  <p className="text-xs text-rose-400 mt-1">
                    Real-network anchoring failed ({assessment.drunix?.error || 'Gateway unreachable'}). Assessment was NOT marked committed.
                  </p>
                )}
              </div>

              <button
                onClick={handleVerifyOnChain}
                disabled={verifyingDigest}
                className="px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white rounded-xl text-xs font-bold transition-all shadow-sm cursor-pointer flex items-center gap-2"
              >
                <span>🔍</span>
                {verifyingDigest ? 'Verifying Integrity...' : 'Verify Cryptographic Digest'}
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs font-mono">
              <div className="p-3 bg-slate-900/90 rounded-xl border border-slate-800 space-y-1">
                <span className="text-[10px] text-slate-400 uppercase font-bold block">Canonical Feature Digest (SHA-256)</span>
                <span className="text-sky-300 break-all text-[11px]">{assessment.feature_digest}</span>
              </div>

              <div className="p-3 bg-slate-900/90 rounded-xl border border-slate-800 space-y-1">
                <span className="text-[10px] text-slate-400 uppercase font-bold block">Salted Worker Hash (No PII On-Chain)</span>
                <span className="text-emerald-300 break-all text-[11px]">{assessment.worker_hash}</span>
              </div>
            </div>

            {digestResult && (
              <div className={`p-4 rounded-xl text-xs border ${
                digestResult.verified
                  ? 'bg-emerald-950/80 border-emerald-600 text-emerald-200'
                  : 'bg-rose-950/80 border-rose-600 text-rose-200'
              }`}>
                <div className="font-bold flex items-center gap-2 text-sm mb-1">
                  <span>{digestResult.verified ? '✓ DIGEST VERIFIED ON DRUNIX' : '✕ INTEGRITY FAILURE'}</span>
                </div>
                <p className="text-[11px] opacity-90 leading-relaxed">
                  Off-chain 63-feature canonical JSON hash reproduces byte-for-byte and matches the on-chain anchor on Block #{digestResult.blockNumber} (Tx: {digestResult.txId}).
                </p>
              </div>
            )}

            <div className="text-[11px] text-slate-400 leading-relaxed border-t border-slate-900 pt-3">
              🔒 <strong>DPDP Compliance Invariant:</strong> Raw statements, bank account numbers, transactions, names, and feature vectors are strictly kept off-chain. Only pseudonymous salted digests and reason codes reside on the ledger.
            </div>
          </div>

          {/* ML Limitations Notice */}
          <div className="p-4 bg-slate-100 rounded-2xl border border-slate-200 text-slate-600 text-xs space-y-1">
            <h4 className="font-bold text-slate-800">FinTech Assessment Notice & Model Validation Scope:</h4>
            <p className="leading-relaxed">
              GigWala prepares earning evidence and structured risk scores. It is not a lender and does not approve or reject loans. The underlying ML risk model is currently validated against synthetic label benchmarks; it does not claim proven predictive accuracy over real-world repayment until observed 6-month loan outcomes are recorded.
            </p>
          </div>
        </div>
      ) : (
        <div className="bg-white p-12 text-center rounded-2xl border border-dashed border-slate-300 space-y-3">
          <div className="text-4xl">📊</div>
          <h2 className="text-base font-bold text-slate-800">No Assessment Found</h2>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Upload your bank statement and platform payout slips, or click 'Run Assessment Engine' above to calculate your GigWala score.
          </p>
        </div>
      )}
    </div>
  );
};

export default AssessmentView;
