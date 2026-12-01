import React, { useState, useEffect } from 'react';
import { api, UploadedDocument } from '../services/api';
import { StatusBadge } from '../components/Badges';

export const DocumentUpload: React.FC = () => {
  const [documents, setDocuments] = useState<UploadedDocument[]>([]);
  const [loading, setLoading] = useState(true);

  // Form states
  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState('bank_statement');
  const [platform, setPlatform] = useState('Swiggy');
  const [uploading, setUploading] = useState(false);
  const [uploadResult, setUploadResult] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    loadDocuments();
  }, []);

  const loadDocuments = async () => {
    setLoading(true);
    try {
      const data = await api.getDocuments();
      setDocuments(data);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      setFile(e.target.files[0]);
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      setError('Please select a file to upload');
      return;
    }
    setError(null);
    setUploadResult(null);
    setUploading(true);

    try {
      const res = await api.uploadDocument(file, docType, platform);
      setUploadResult(res);
      setFile(null);
      // Reset file input element
      const input = document.getElementById('file-upload') as HTMLInputElement;
      if (input) input.value = '';
      loadDocuments();
    } catch (err: any) {
      setError(err.message || 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">Financial Evidence & Statements</h1>
        <p className="text-xs text-slate-500 mt-1">
          Upload 3 months of bank statements and platform payout slips. Reconciled evidence unlocks lower interest rates and formal credit.
        </p>
      </div>

      {/* Verification Logic Callout */}
      <div className="bg-sky-50 border border-sky-200 p-5 rounded-2xl text-xs text-slate-700 space-y-2">
        <h3 className="font-bold text-sky-900 flex items-center gap-1.5 text-sm">
          <span>💡</span> Why both Bank Statements AND Platform Payout Slips are required
        </h3>
        <p className="leading-relaxed">
          <strong>1. Bank Statement:</strong> Proves money arrived and tracks essential outflows. However, banks do not attest who sent the money, so bank lines alone are classified as <em>PROBABLE</em> income (Evidence Grade E4).
        </p>
        <p className="leading-relaxed">
          <strong>2. Platform Payout Slips:</strong> Must match uploaded bank statement credits by bank reference (primary) or unique date/amount (supporting). Unmatched, duplicate, or conflicting records are flagged and never silently marked verified.
        </p>
        <p className="leading-relaxed text-slate-500">
          Note: GigWala currently verifies uploaded user-authorized documents (no direct bank or UPI PSP API claims are made).
        </p>
        <p className="leading-relaxed font-mono text-[11px] bg-white p-2 rounded-lg border border-sky-100 text-sky-900">
          Mathematical invariant: Opening Balance + Total Credits − Total Debits == Closing Balance (within ₹1.00 tolerance)
        </p>
      </div>

      {/* Upload Form Card */}
      <div className="bg-white p-6 sm:p-8 rounded-2xl border border-slate-200 shadow-xs">
        <h2 className="text-base font-bold text-slate-900 mb-4">Upload New Document</h2>

        {error && (
          <div className="mb-4 p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-700">
            {error}
          </div>
        )}

        {uploadResult && (
          <div className={`mb-6 p-4 rounded-xl text-xs border ${
            uploadResult.status === 'verified'
              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
              : (uploadResult.status === 'reconciliation_failed' ? 'bg-rose-50 border-rose-200 text-rose-800' : 'bg-amber-50 border-amber-200 text-amber-800')
          }`}>
            <div className="font-bold mb-1">
              {uploadResult.status === 'verified' ? '✓ Document Verified & Reconciled!' : '⚠️ Document Processing Notice'}
            </div>
            <p>{uploadResult.details?.message || uploadResult.details?.error || 'Document processed'}</p>
            {uploadResult.reconciliation_gap > 0 && (
              <p className="mt-1 font-mono">
                Reconciliation Gap: ₹{uploadResult.reconciliation_gap.toFixed(2)} (Calculated: ₹{uploadResult.calculated_closing.toFixed(2)} vs Statement: ₹{uploadResult.closing_balance.toFixed(2)})
              </p>
            )}
          </div>
        )}

        <form onSubmit={handleUpload} className="space-y-5">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Document Category</label>
              <select
                value={docType}
                onChange={(e) => setDocType(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-xl focus:ring-2 focus:ring-sky-500 bg-white"
              >
                <option value="bank_statement">Bank Account Statement (3 Months)</option>
                <option value="platform_payout">Platform Weekly Payout Slips</option>
                <option value="identity">Identity / Platform Partner Badge</option>
                <option value="other">Other Financial Support Record</option>
              </select>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Paying Platform / Bank Name</label>
              <select
                value={platform}
                onChange={(e) => setPlatform(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-xl focus:ring-2 focus:ring-sky-500 bg-white"
              >
                <option value="Swiggy">Swiggy Delivery Partner</option>
                <option value="Zomato">Zomato Delivery Partner</option>
                <option value="Uber">Uber Driver Partner</option>
                <option value="Ola">Ola Partner</option>
                <option value="Urban Company">Urban Company Professional</option>
                <option value="Blinkit">Blinkit Delivery</option>
                <option value="State Bank of India">State Bank of India (Bank)</option>
                <option value="HDFC Bank">HDFC Bank (Bank)</option>
                <option value="ICICI Bank">ICICI Bank (Bank)</option>
                <option value="Other">Other Bank / Platform</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Select File (.PDF, .CSV, .XLSX)</label>
            <input
              id="file-upload"
              type="file"
              required
              accept=".pdf,.csv,.xlsx,.txt"
              onChange={handleFileChange}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-xl bg-slate-50/50 file:mr-4 file:py-1 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-semibold file:bg-sky-50 file:text-sky-700 hover:file:bg-sky-100 cursor-pointer"
            />
            <span className="text-[10px] text-slate-400 mt-1 block">
              Max file size: 15 MB. Files are processed with strict PII redaction (account numbers, UPI IDs, and phone numbers are tokenized).
            </span>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              disabled={uploading || !file}
              className="bg-slate-900 hover:bg-slate-800 disabled:bg-slate-300 text-white font-semibold text-xs px-5 py-2.5 rounded-xl shadow-xs transition-all cursor-pointer"
            >
              {uploading ? 'Parsing & Reconciling...' : 'Upload & Reconcile Statement'}
            </button>
          </div>
        </form>
      </div>

      {/* Documents Table */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-xs overflow-hidden">
        <div className="p-5 border-b border-slate-100 flex justify-between items-center">
          <div>
            <h3 className="text-base font-bold text-slate-900">Document Audit & Verification History</h3>
            <p className="text-xs text-slate-500">Every statement verified against mathematical balance invariants</p>
          </div>
          <button
            onClick={loadDocuments}
            className="text-xs text-slate-600 hover:text-slate-900 px-3 py-1 bg-slate-100 rounded-lg cursor-pointer"
          >
            ↻ Refresh
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-600 font-semibold border-b border-slate-100">
              <tr>
                <th className="p-3.5">Filename</th>
                <th className="p-3.5">Category</th>
                <th className="p-3.5">Platform/Bank</th>
                <th className="p-3.5">Opening Bal</th>
                <th className="p-3.5">Closing Bal</th>
                <th className="p-3.5">Reconciliation</th>
                <th className="p-3.5">Status</th>
                <th className="p-3.5">Uploaded</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {documents.length === 0 ? (
                <tr>
                  <td colSpan={8} className="p-8 text-center text-slate-400">
                    No documents uploaded yet. Upload bank statements or payout slips above.
                  </td>
                </tr>
              ) : (
                documents.map((d) => (
                  <tr key={d.id} className="hover:bg-slate-50/50">
                    <td className="p-3.5 font-medium text-slate-900">
                      <div className="truncate max-w-[200px]" title={d.filename}>{d.filename}</div>
                      <div className="text-[10px] text-slate-400 font-mono">{(d.file_size / 1024).toFixed(1)} KB</div>
                    </td>
                    <td className="p-3.5 capitalize text-slate-600">{d.document_type.replace('_', ' ')}</td>
                    <td className="p-3.5 text-slate-800">{d.platform_name || 'N/A'}</td>
                    <td className="p-3.5 font-mono text-slate-600">
                      {d.document_type === 'bank_statement' ? `₹${d.opening_balance.toLocaleString('en-IN')}` : '—'}
                    </td>
                    <td className="p-3.5 font-mono text-slate-600">
                      {d.document_type === 'bank_statement' ? `₹${d.closing_balance.toLocaleString('en-IN')}` : '—'}
                    </td>
                    <td className="p-3.5 font-mono">
                      {d.document_type === 'bank_statement' ? (
                        d.reconciliation_gap <= 1.0 ? (
                          <span className="text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded text-[11px] font-bold">
                            ✓ Gap ₹{d.reconciliation_gap.toFixed(2)}
                          </span>
                        ) : (
                          <span className="text-rose-700 bg-rose-50 px-2 py-0.5 rounded text-[11px] font-bold">
                            ✕ Gap ₹{d.reconciliation_gap.toFixed(2)}
                          </span>
                        )
                      ) : (
                        <span className={`px-2 py-0.5 rounded text-[11px] font-bold ${
                          d.status === 'verified'
                            ? 'text-emerald-700 bg-emerald-50'
                            : d.status === 'unmatched' || d.status === 'duplicate' || d.status === 'conflicting'
                            ? 'text-amber-700 bg-amber-50'
                            : 'text-blue-700 bg-blue-50'
                        }`}>
                          {d.details?.matched_settlements
                            ? `${d.details.matched_settlements} Matched`
                            : d.unmatched_count
                            ? `${d.unmatched_count} Unmatched`
                            : 'Parsed Payout'}
                        </span>
                      )}
                    </td>
                    <td className="p-3.5">
                      <StatusBadge status={d.status} />
                    </td>
                    <td className="p-3.5 text-slate-400 text-[11px]">
                      {new Date(d.created_at).toLocaleDateString()}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

export default DocumentUpload;
