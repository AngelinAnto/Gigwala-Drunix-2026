import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useNavigate, Link } from 'react-router-dom';
import { api, DrunixBlock } from '../services/api';
import Navbar from '../components/Navbar';

const statusColor: Record<string, string> = {
  simulated: 'bg-sky-500/20 text-sky-400 border border-sky-500/30',
  committed: 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30',
  pending: 'bg-amber-500/20 text-amber-400 border border-amber-500/30',
  failed: 'bg-red-500/20 text-red-400 border border-red-500/30',
};

const bandColor: Record<string, string> = {
  C1_STRONG: 'text-emerald-400',
  C2_ADEQUATE: 'text-sky-400',
  C3_TIGHT: 'text-amber-400',
  C4_STRETCHED: 'text-orange-400',
  C5_NOT_SERVICEABLE: 'text-red-400',
};

function truncate(s: string, n: number) {
  if (!s) return '—';
  return s.length > n ? s.slice(0, n) + '…' : s;
}

const DrunixExplorer: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [blocks, setBlocks] = useState<DrunixBlock[]>([]);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<DrunixBlock | null>(null);
  const [verifyResult, setVerifyResult] = useState<any>(null);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    api.getDrunixExplorer()
      .then(d => setBlocks(d.blocks || []))
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  }, [user]);

  const verify = async (block: DrunixBlock) => {
    setSelected(block);
    setVerifyResult(null);
    setVerifying(true);
    try {
      const r = await api.verifyDrunixDigest(block.assessment_id);
      setVerifyResult(r);
    } catch (e: any) {
      setVerifyResult({ verified: false, error: e.message });
    } finally {
      setVerifying(false);
    }
  };

  if (loading) return (
    <div className="min-h-screen bg-slate-900"><Navbar />
      <div className="flex items-center justify-center h-96"><div className="w-10 h-10 border-4 border-sky-500 border-t-transparent rounded-full animate-spin" /></div>
    </div>
  );

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      <Navbar />
      <div className="max-w-7xl mx-auto px-4 py-8">
        <div className="mb-6">
          <Link to="/admin/dashboard" className="text-sky-400 text-sm hover:underline">← Admin Dashboard</Link>
          <h1 className="text-2xl font-bold text-white mt-2">DRUNIX Blockchain Explorer</h1>
          <p className="text-slate-400 text-sm mt-1">Tamper-evident assessment ledger anchored on Hyperledger Fabric (DRUNIX network).</p>
        </div>

        {error && <div className="bg-red-900/30 border border-red-500/40 rounded-xl p-3 mb-5 text-red-300 text-sm">{error}</div>}

        {/* Architecture note */}
        <div className="bg-violet-900/20 border border-violet-500/30 rounded-2xl p-5 mb-6">
          <div className="flex items-start gap-3">
            <span className="text-2xl">🔗</span>
            <div>
              <h3 className="font-semibold text-violet-300">How DRUNIX Works</h3>
              <p className="text-slate-400 text-sm mt-1">
                Every GigWala assessment is hashed (SHA-256 feature digest) and submitted as a chaincode transaction to the
                <span className="text-violet-300 font-medium"> DRUNIX AssessmentRegistry</span> smart contract.
                Each block stores the worker hash (anonymised), capacity band, evidence grade, routing decision, and a link to the previous block hash —
                creating an auditable, immutable chain. No PII is stored on-chain.
              </p>
              <div className="flex gap-3 mt-2 flex-wrap">
                <span className="text-xs px-2 py-1 bg-violet-500/20 text-violet-300 rounded-full">Channel: gigwala-channel</span>
                <span className="text-xs px-2 py-1 bg-violet-500/20 text-violet-300 rounded-full">MSP: GigWalaMSP</span>
                <span className="text-xs px-2 py-1 bg-sky-500/20 text-sky-300 rounded-full">Mode: Simulated (Hackathon PoC)</span>
              </div>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {/* Block list */}
          <div className="lg:col-span-2 bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-700 flex items-center justify-between">
              <h2 className="font-semibold text-white">Assessment Blocks ({blocks.length})</h2>
              <span className="text-xs text-slate-500">Latest first</span>
            </div>
            {blocks.length === 0 ? (
              <div className="p-10 text-center text-slate-400">No blocks yet. Run an assessment to populate the ledger.</div>
            ) : (
              <div className="divide-y divide-slate-700/50 max-h-[65vh] overflow-y-auto">
                {[...blocks].reverse().map((block, idx) => (
                  <div key={block.id}
                    onClick={() => verify(block)}
                    className={`p-5 cursor-pointer hover:bg-slate-700/50 transition ${selected?.id === block.id ? 'bg-slate-700/70 border-l-2 border-violet-500' : ''}`}>
                    <div className="flex items-start justify-between gap-2 mb-2">
                      <div className="flex items-center gap-2">
                        <span className="text-slate-500 text-xs font-mono">#{block.block_number}</span>
                        <span className={`text-xs px-2 py-0.5 rounded-full ${statusColor[block.status] || 'bg-slate-700 text-slate-400'}`}>{block.status}</span>
                      </div>
                      <span className="text-slate-500 text-xs">{new Date(block.timestamp).toLocaleString('en-IN')}</span>
                    </div>
                    <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
                      <div>
                        <p className="text-slate-500">Worker Hash</p>
                        <p className="text-slate-300 font-mono">{truncate(block.worker_hash, 10)}</p>
                      </div>
                      <div>
                        <p className="text-slate-500">Band</p>
                        <p className={`font-semibold ${bandColor[block.affordability_band] || 'text-slate-300'}`}>
                          {block.affordability_band?.replace('_', ' ').replace('_', ' ') || '—'}
                        </p>
                      </div>
                      <div>
                        <p className="text-slate-500">Grade</p>
                        <p className="text-white font-semibold">{block.evidence_grade || '—'}</p>
                      </div>
                      <div>
                        <p className="text-slate-500">Routing</p>
                        <p className="text-slate-300">{block.routing || '—'}</p>
                      </div>
                    </div>
                    <div className="mt-2">
                      <p className="text-slate-500 text-xs">TX: <span className="font-mono text-slate-400">{truncate(block.tx_id, 20)}</span></p>
                      {idx < blocks.length - 1 && (
                        <div className="mt-1 flex items-center gap-1">
                          <span className="text-slate-600 text-xs font-mono">prev:</span>
                          <span className="text-slate-500 text-xs font-mono">{truncate(block.prev_block_hash, 16)}</span>
                          <span className="text-slate-600 text-xs">→</span>
                          <span className="text-violet-400 text-xs font-mono">{truncate(block.block_hash, 16)}</span>
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Verification panel */}
          <div className="bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-700">
              <h2 className="font-semibold text-white">Digest Verification</h2>
            </div>
            {!selected ? (
              <div className="p-8 text-center text-slate-400 text-sm">Click a block to verify its SHA-256 digest.</div>
            ) : (
              <div className="p-5 space-y-4">
                <div className="bg-slate-700/50 rounded-xl p-4">
                  <p className="text-xs text-slate-400 mb-1">Assessment ID</p>
                  <p className="text-white text-xs font-mono break-all">{selected.assessment_id}</p>
                </div>
                <div className="bg-slate-700/50 rounded-xl p-4">
                  <p className="text-xs text-slate-400 mb-1">Feature Digest (SHA-256)</p>
                  <p className="text-sky-300 text-xs font-mono break-all">{selected.feature_digest}</p>
                </div>
                <div className="bg-slate-700/50 rounded-xl p-4">
                  <p className="text-xs text-slate-400 mb-1">Block Hash</p>
                  <p className="text-violet-300 text-xs font-mono break-all">{selected.block_hash}</p>
                </div>

                {verifying && (
                  <div className="flex items-center gap-2 text-slate-400 text-sm">
                    <div className="w-4 h-4 border-2 border-sky-500 border-t-transparent rounded-full animate-spin" />
                    Verifying digest…
                  </div>
                )}

                {verifyResult && (
                  <div className={`rounded-xl p-4 ${verifyResult.verified ? 'bg-emerald-900/30 border border-emerald-500/30' : 'bg-red-900/30 border border-red-500/30'}`}>
                    <div className="flex items-center gap-2 mb-2">
                      <span>{verifyResult.verified ? '✅' : '❌'}</span>
                      <span className={`font-semibold text-sm ${verifyResult.verified ? 'text-emerald-300' : 'text-red-300'}`}>
                        {verifyResult.verified ? 'Digest Verified' : 'Verification Failed'}
                      </span>
                    </div>
                    {verifyResult.stored_digest && (
                      <p className="text-xs text-slate-400 mt-1">Stored: <span className="font-mono text-slate-300">{truncate(verifyResult.stored_digest, 20)}</span></p>
                    )}
                    {verifyResult.computed_digest && (
                      <p className="text-xs text-slate-400">Computed: <span className="font-mono text-slate-300">{truncate(verifyResult.computed_digest, 20)}</span></p>
                    )}
                    {verifyResult.error && <p className="text-red-400 text-xs mt-1">{verifyResult.error}</p>}
                    {verifyResult.message && <p className="text-slate-400 text-xs mt-1">{verifyResult.message}</p>}
                  </div>
                )}

                <div className="p-3 bg-slate-700/30 rounded-xl">
                  <p className="text-xs text-slate-500">
                    The feature digest is recomputed from the stored 63 assessment features and compared against the value anchored on DRUNIX.
                    A mismatch indicates post-hoc tampering.
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default DrunixExplorer;
