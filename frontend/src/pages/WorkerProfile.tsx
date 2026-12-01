import React, { useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { api, WorkerProfile as WP } from '../services/api';
import Navbar from '../components/Navbar';

const PLATFORMS = ['Swiggy', 'Zomato', 'Uber', 'Ola', 'Urban Company', 'Dunzo', 'Blinkit', 'Porter', 'Other'];
const VEHICLES = ['Bicycle', 'Motorcycle', 'Car', 'Auto', 'Van', 'None'];
const CITIES = ['Mumbai', 'Delhi', 'Bangalore', 'Hyderabad', 'Chennai', 'Kolkata', 'Pune', 'Ahmedabad', 'Other'];

const WorkerProfile: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [profile, setProfile] = useState<WP | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [consentLoading, setConsentLoading] = useState(false);
  const [success, setSuccess] = useState('');
  const [error, setError] = useState('');

  const [form, setForm] = useState({
    full_name: '',
    phone: '',
    city: '',
    platforms: [] as string[],
    primary_platform: '',
    vehicle_type: '',
    years_in_gig: 1,
    monthly_target_earnings: 20000,
  });

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    api.getWorkerProfile().then(d => {
      const p: WP = d.profile;
      setProfile(p);
      setForm({
        full_name: p.full_name || '',
        phone: p.phone || '',
        city: p.city || '',
        platforms: p.platforms || [],
        primary_platform: p.primary_platform || '',
        vehicle_type: p.vehicle_type || '',
        years_in_gig: p.years_in_gig || 1,
        monthly_target_earnings: p.monthly_target_earnings || 20000,
      });
    }).catch(e => setError(e.message)).finally(() => setLoading(false));
  }, [user]);

  const togglePlatform = (p: string) => {
    setForm(f => ({
      ...f,
      platforms: f.platforms.includes(p) ? f.platforms.filter(x => x !== p) : [...f.platforms, p],
    }));
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true); setError(''); setSuccess('');
    try {
      await api.updateWorkerProfile({ ...form, platforms: form.platforms });
      setSuccess('Profile updated successfully.');
    } catch (e: any) { setError(e.message); }
    finally { setSaving(false); }
  };

  const handleConsent = async (grant = true) => {
    setConsentLoading(true); setError(''); setSuccess('');
    try {
      await api.submitConsent('INCOME_ASSESSMENT_AND_REPAYMENT_ONLY', grant, 'DPDP-2023-v1');
      setSuccess(grant ? 'DPDP consent recorded.' : 'DPDP consent withdrawn. New processing blocked.');
      const d = await api.getWorkerProfile();
      setProfile(d.profile || d);
    } catch (e: any) { setError(e.message); }
    finally { setConsentLoading(false); }
  };

  if (loading) return (
    <div className="min-h-screen bg-slate-900"><Navbar />
      <div className="flex items-center justify-center h-96"><div className="w-10 h-10 border-4 border-sky-500 border-t-transparent rounded-full animate-spin" /></div>
    </div>
  );

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      <Navbar />
      <div className="max-w-2xl mx-auto px-4 py-8">
        <div className="mb-6">
          <Link to="/worker/dashboard" className="text-sky-400 text-sm hover:underline">← Back to Dashboard</Link>
          <h1 className="text-2xl font-bold text-white mt-2">My Profile</h1>
          <p className="text-slate-400 text-sm">Update your gig work details to improve assessment accuracy.</p>
        </div>

        {success && <div className="bg-emerald-900/30 border border-emerald-500/40 rounded-xl p-3 mb-4 text-emerald-300 text-sm">{success}</div>}
        {error && <div className="bg-red-900/30 border border-red-500/40 rounded-xl p-3 mb-4 text-red-300 text-sm">{error}</div>}

        {/* DPDP Consent Card */}
        <div className={`rounded-2xl border p-5 mb-6 ${profile?.consent_given ? 'bg-emerald-900/20 border-emerald-500/30' : 'bg-amber-900/20 border-amber-500/40'}`}>
          <div className="flex items-start gap-3">
            <span className="text-2xl">{profile?.consent_given ? '✅' : '⚠️'}</span>
            <div className="flex-1">
              <h3 className={`font-semibold ${profile?.consent_given ? 'text-emerald-300' : 'text-amber-300'}`}>
                {profile?.consent_given ? 'DPDP Consent Active' : 'Consent Required'}
              </h3>
              <p className="text-slate-400 text-xs mt-1">
                {profile?.consent_given
                  ? `Consent granted on ${profile.consent_timestamp ? new Date(profile.consent_timestamp).toLocaleDateString('en-IN') : 'record'}.`
                  : 'Your consent is required under the Digital Personal Data Protection Act, 2023, before we can process your documents and share your assessment with lenders.'}
              </p>
              {profile?.consent_timestamp && (
                <p className="text-slate-500 text-xs mt-1">Scope: Assessment · Document Processing · Lender Sharing</p>
              )}
              {!profile?.consent_given && (
                <button onClick={() => handleConsent(true)} disabled={consentLoading}
                  className="mt-3 px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white rounded-lg text-sm font-medium transition disabled:opacity-50">
                  {consentLoading ? 'Recording…' : 'Give Explicit Consent'}
                </button>
              )}
              {profile?.consent_given && (
                <div className="mt-3 flex gap-2">
                  <button onClick={() => handleConsent(true)} disabled={consentLoading}
                    className="px-3 py-1.5 bg-slate-700 hover:bg-slate-600 text-slate-300 rounded-lg text-xs transition disabled:opacity-50">
                    {consentLoading ? 'Updating…' : 'Renew Consent'}
                  </button>
                  <button onClick={() => handleConsent(false)} disabled={consentLoading}
                    className="px-3 py-1.5 bg-rose-900/50 hover:bg-rose-800/60 text-rose-300 border border-rose-500/30 rounded-lg text-xs transition disabled:opacity-50">
                    Withdraw Consent
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Profile Form */}
        <form onSubmit={handleSave} className="bg-slate-800 rounded-2xl border border-slate-700 p-6 space-y-5">
          <h2 className="font-semibold text-white text-lg mb-2">Personal & Work Details</h2>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-slate-400 text-xs mb-1.5">Full Name</label>
              <input value={form.full_name} onChange={e => setForm(f => ({ ...f, full_name: e.target.value }))}
                className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" required />
            </div>
            <div>
              <label className="block text-slate-400 text-xs mb-1.5">Phone Number</label>
              <input value={form.phone} onChange={e => setForm(f => ({ ...f, phone: e.target.value }))}
                className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" placeholder="+91 XXXXX XXXXX" />
            </div>
          </div>

          <div>
            <label className="block text-slate-400 text-xs mb-1.5">City</label>
            <select value={form.city} onChange={e => setForm(f => ({ ...f, city: e.target.value }))}
              className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500">
              <option value="">Select city…</option>
              {CITIES.map(c => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>

          <div>
            <label className="block text-slate-400 text-xs mb-2">Gig Platforms (select all that apply)</label>
            <div className="flex flex-wrap gap-2">
              {PLATFORMS.map(p => (
                <button type="button" key={p} onClick={() => togglePlatform(p)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition ${form.platforms.includes(p) ? 'bg-sky-600 border-sky-500 text-white' : 'bg-slate-700 border-slate-600 text-slate-300 hover:border-sky-500'}`}>
                  {p}
                </button>
              ))}
            </div>
          </div>

          {form.platforms.length > 0 && (
            <div>
              <label className="block text-slate-400 text-xs mb-1.5">Primary Platform</label>
              <select value={form.primary_platform} onChange={e => setForm(f => ({ ...f, primary_platform: e.target.value }))}
                className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500">
                <option value="">Select primary…</option>
                {form.platforms.map(p => <option key={p} value={p}>{p}</option>)}
              </select>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-slate-400 text-xs mb-1.5">Vehicle Type</label>
              <select value={form.vehicle_type} onChange={e => setForm(f => ({ ...f, vehicle_type: e.target.value }))}
                className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500">
                <option value="">Select…</option>
                {VEHICLES.map(v => <option key={v} value={v}>{v}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-slate-400 text-xs mb-1.5">Years in Gig Work</label>
              <input type="number" min={0} max={30} value={form.years_in_gig}
                onChange={e => setForm(f => ({ ...f, years_in_gig: parseInt(e.target.value) || 0 }))}
                className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" />
            </div>
          </div>

          <div>
            <label className="block text-slate-400 text-xs mb-1.5">Monthly Earnings Target (₹)</label>
            <input type="number" min={0} step={500} value={form.monthly_target_earnings}
              onChange={e => setForm(f => ({ ...f, monthly_target_earnings: parseInt(e.target.value) || 0 }))}
              className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" />
          </div>

          <button type="submit" disabled={saving}
            className="w-full py-2.5 bg-sky-600 hover:bg-sky-500 text-white rounded-xl font-semibold transition disabled:opacity-50">
            {saving ? 'Saving…' : 'Save Profile'}
          </button>
        </form>

        <div className="mt-4 p-4 bg-slate-800/60 border border-slate-700 rounded-xl">
          <p className="text-slate-500 text-xs">
            🔒 Your data is handled under the <strong className="text-slate-400">Digital Personal Data Protection Act, 2023</strong>.
            It is used only for creditworthiness assessment. You may withdraw consent at any time by contacting support.
          </p>
        </div>
      </div>
    </div>
  );
};

export default WorkerProfile;
