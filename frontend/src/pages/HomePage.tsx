import React from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

const PERSONAS = [
  { key: 'selvi', label: 'Selvi R', role: 'Worker · Strong (GAI 82.5)', color: 'emerald', emoji: '👷‍♀️' },
  { key: 'karthik', label: 'Karthik M', role: 'Worker · Incomplete (C5)', color: 'amber', emoji: '🧑‍🔧' },
  { key: 'rajesh', label: 'Rajesh K', role: 'Worker · Overdue (C3)', color: 'orange', emoji: '🚴' },
  { key: 'lender', label: 'Citi Lender', role: 'Bank / NBFC', color: 'purple', emoji: '🏦' },
  { key: 'admin', label: 'Platform Admin', role: 'Admin', color: 'sky', emoji: '🛡️' },
] as const;

const colorMap: Record<string, string> = {
  emerald: 'border-emerald-500/40 hover:border-emerald-500/80 bg-emerald-500/10',
  amber: 'border-amber-500/40 hover:border-amber-500/80 bg-amber-500/10',
  orange: 'border-orange-500/40 hover:border-orange-500/80 bg-orange-500/10',
  purple: 'border-purple-500/40 hover:border-purple-500/80 bg-purple-500/10',
  sky: 'border-sky-500/40 hover:border-sky-500/80 bg-sky-500/10',
};

const HomePage: React.FC = () => {
  const { user, switchDemoUser } = useAuth();
  const navigate = useNavigate();

  const handlePersona = async (key: typeof PERSONAS[number]['key']) => {
    await switchDemoUser(key);
    if (key === 'admin') navigate('/admin/dashboard');
    else if (key === 'lender') navigate('/lender/dashboard');
    else navigate('/worker/dashboard');
  };

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      {/* Nav */}
      <nav className="border-b border-slate-800 px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <span className="text-2xl">🏗️</span>
          <div>
            <span className="font-bold text-white text-lg">GigWala</span>
            <span className="ml-2 text-xs px-2 py-0.5 rounded-full bg-sky-500/20 text-sky-400 border border-sky-500/30">DRUNIX PoC</span>
          </div>
        </div>
        <div className="flex items-center gap-3">
          {user ? (
            <Link to="/dashboard" className="px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white rounded-xl text-sm font-medium transition">
              Go to Dashboard →
            </Link>
          ) : (
            <>
              <Link to="/login" className="text-slate-300 hover:text-white text-sm transition">Sign In</Link>
              <Link to="/register" className="px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white rounded-xl text-sm font-medium transition">Register</Link>
            </>
          )}
        </div>
      </nav>

      {/* Hero */}
      <section className="max-w-5xl mx-auto px-6 py-20 text-center">
        <div className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-violet-500/20 border border-violet-500/30 text-violet-300 text-xs mb-6">
          🏆 DRUNIX Hackathon · CHL-7007 · Citi × India Blockchain Forum
        </div>
        <h1 className="text-5xl md:text-6xl font-bold text-white mb-6 leading-tight">
          Financial credibility<br/>
          <span className="text-sky-400">for India's gig workers</span>
        </h1>
        <p className="text-slate-400 text-xl max-w-3xl mx-auto mb-10 leading-relaxed">
          GigWala converts platform earnings and financial activity into verifiable, structured evidence —
          anchored on the <span className="text-violet-300 font-medium">DRUNIX blockchain</span> — so banks and NBFCs can make
          informed, fair lending decisions.
        </p>
        <div className="flex flex-wrap gap-4 justify-center">
          <Link to="/register" className="px-8 py-3.5 bg-sky-600 hover:bg-sky-500 text-white rounded-xl font-semibold text-lg transition">
            Start for Free
          </Link>
          <a href="#demo" className="px-8 py-3.5 bg-slate-800 hover:bg-slate-700 border border-slate-600 text-white rounded-xl font-semibold text-lg transition">
            Try Demo ↓
          </a>
        </div>
      </section>

      {/* Platform callout */}
      <div className="max-w-4xl mx-auto px-6 mb-16">
        <div className="bg-amber-900/20 border border-amber-500/30 rounded-2xl p-5 text-center">
          <p className="text-amber-300 text-sm font-medium">⚠️ GigWala is a credit-assessment platform — not a lender, bank, or payment processor.</p>
          <p className="text-slate-400 text-xs mt-1">All lending decisions are made exclusively by participating banks and NBFCs. GigWala provides evidence; lenders decide.</p>
        </div>
      </div>

      {/* Features */}
      <section className="max-w-6xl mx-auto px-6 pb-20">
        <h2 className="text-3xl font-bold text-white text-center mb-12">How it works</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 mb-16">
          {[
            { icon: '📄', title: 'Upload evidence', desc: 'Workers securely upload bank statements and platform payout slips. GigWala verifies and reconciles them.' },
            { icon: '📊', title: 'Assessment Index', desc: 'The GigWala Assessment Index (0–100) scores four pillars: Earnings, Regularity, Stability, and Commitment.' },
            { icon: '🔗', title: 'DRUNIX anchoring', desc: 'Every assessment is SHA-256 hashed and anchored on the DRUNIX (Hyperledger Fabric) blockchain — tamper-evident.' },
            { icon: '🏦', title: 'Lender review', desc: 'Banks and NBFCs review structured evidence, the GAI score, and affordability bands to make their own lending decisions.' },
            { icon: '📅', title: 'Repayment tracking', desc: 'Once a lender disburses a loan, GigWala tracks the repayment schedule and confirms lender-recorded payments.' },
            { icon: '🛡️', title: 'DPDP compliant', desc: 'All data processing follows the Digital Personal Data Protection Act, 2023. Workers control their own consent.' },
          ].map(f => (
            <div key={f.title} className="bg-slate-800 rounded-2xl p-6 border border-slate-700 hover:border-slate-500 transition">
              <div className="text-3xl mb-4">{f.icon}</div>
              <h3 className="font-semibold text-white mb-2">{f.title}</h3>
              <p className="text-slate-400 text-sm leading-relaxed">{f.desc}</p>
            </div>
          ))}
        </div>

        {/* Architecture diagram */}
        <div className="bg-slate-800 rounded-2xl border border-slate-700 p-8 mb-16">
          <h2 className="text-xl font-bold text-white mb-6 text-center">System Architecture</h2>
          <div className="font-mono text-xs text-slate-400 overflow-x-auto">
            <pre className="whitespace-pre leading-relaxed text-center mx-auto inline-block text-left">{`
  Worker App                 Backend (Tornado / Python)         DRUNIX (Hyperledger Fabric)
  ─────────                  ─────────────────────────          ──────────────────────────
  Upload docs   ──────────►  Document Service                   
  Request GAI   ──────────►  Assessment Engine (63 features)
                             ├── Earnings pillar  (30%)
                             ├── Regularity pillar (25%)
                             ├── Stability pillar  (15%)
                             └── Commitment pillar (30%)
                             │
                             ├── SHA-256 feature digest ──────► AssessmentRegistry.go
                             │                                   (immutable chaincode tx)
                             └── PDF report generation
  View score    ◄──────────  GAI + band + grade + reasons       Block confirmed ✓

  Lender Portal ──────────►  Loan lifecycle service
  Review apps                ├── approve / reject
  Confirm payments           ├── repayment schedule
  Schedule revision          └── audit trail          ──────►  Decision anchoring
`}</pre>
          </div>
        </div>

        {/* Assessment pillars */}
        <div className="bg-slate-800 rounded-2xl border border-slate-700 p-8 mb-16">
          <h2 className="text-xl font-bold text-white mb-2 text-center">GigWala Assessment Index</h2>
          <p className="text-slate-400 text-sm text-center mb-6">Four pillars · 63 features · Score 0–100</p>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {[
              { pillar: 'Earnings Capacity', weight: '30%', color: 'sky', icon: '💰' },
              { pillar: 'Income Regularity', weight: '25%', color: 'emerald', icon: '📈' },
              { pillar: 'Stability', weight: '15%', color: 'amber', icon: '⚖️' },
              { pillar: 'Commitment', weight: '30%', color: 'purple', icon: '🎯' },
            ].map(p => (
              <div key={p.pillar} className="bg-slate-700/50 rounded-xl p-4 text-center">
                <div className="text-2xl mb-2">{p.icon}</div>
                <p className="text-white font-semibold text-sm">{p.pillar}</p>
                <p className={`text-${p.color}-400 font-bold text-xl mt-1`}>{p.weight}</p>
              </div>
            ))}
          </div>
          <p className="text-slate-500 text-xs text-center mt-4">
            ℹ️ The GAI is derived from synthetic training data for this hackathon PoC.
            It has not been validated against real repayment outcomes and should not be used as a sole lending criterion.
          </p>
        </div>

        {/* Demo personas */}
        <section id="demo" className="scroll-mt-8">
          <h2 className="text-3xl font-bold text-white text-center mb-3">Try the Live Demo</h2>
          <p className="text-slate-400 text-center text-sm mb-8">
            Five pre-seeded personas — click any card to log in instantly.
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-5 gap-4">
            {PERSONAS.map(p => (
              <button key={p.key} onClick={() => handlePersona(p.key)}
                className={`rounded-2xl border p-5 text-center transition cursor-pointer ${colorMap[p.color]}`}>
                <div className="text-3xl mb-2">{p.emoji}</div>
                <p className="font-semibold text-white text-sm">{p.label}</p>
                <p className="text-slate-400 text-xs mt-1">{p.role}</p>
              </button>
            ))}
          </div>
          <p className="text-slate-500 text-xs text-center mt-4">
            Credentials: workers use <code className="text-slate-400">Worker123!</code> · lender uses <code className="text-slate-400">Lender123!</code> · admin uses <code className="text-slate-400">Admin123!</code>
          </p>
        </section>
      </section>

      {/* Footer */}
      <footer className="border-t border-slate-800 px-6 py-8 text-center">
        <p className="text-slate-500 text-sm">
          GigWala · DRUNIX Hackathon PoC · CHL-7007 · Built with Hyperledger Fabric, Python (Tornado), React, and Tailwind CSS
        </p>
        <p className="text-slate-600 text-xs mt-2">
          Not a financial product. Assessment scores are not loan approvals. All lending decisions are made by lenders.
        </p>
      </footer>
    </div>
  );
};

export default HomePage;
