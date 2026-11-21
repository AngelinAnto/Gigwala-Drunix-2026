import React, { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';

export const Login: React.FC = () => {
  const { login, switchDemoUser } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
      navigate('/');
    } catch (err: any) {
      setError(err.message || 'Login failed');
    } finally {
      setSubmitting(false);
    }
  };

  const handleQuickDemo = async (persona: 'selvi' | 'karthik' | 'rajesh' | 'lender' | 'admin') => {
    setSubmitting(true);
    try {
      await switchDemoUser(persona);
      if (persona === 'lender') navigate('/lender/dashboard');
      else if (persona === 'admin') navigate('/admin/dashboard');
      else if (persona === 'rajesh') navigate('/worker/repayments');
      else navigate('/worker/dashboard');
    } catch (err: any) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto px-4 py-12">
      <div className="text-center mb-8">
        <div className="inline-flex items-center justify-center w-12 h-12 rounded-2xl bg-gradient-to-tr from-sky-600 to-indigo-600 text-white font-extrabold text-xl shadow-md mb-3">
          GW
        </div>
        <h1 className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
          Welcome to GigWala
        </h1>
        <p className="text-sm text-slate-600 mt-1 max-w-md mx-auto">
          India's DRUNIX-powered financial credibility & repayment platform for platform gig workers.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
        {/* Quick Demo Access Card */}
        <div className="lg:col-span-6 bg-gradient-to-br from-slate-900 to-slate-800 text-white p-6 rounded-2xl shadow-lg border border-slate-700">
          <div className="flex items-center gap-2 mb-3">
            <span className="text-amber-400 font-bold">⚡ HACKATHON JURY QUICK ACCESS</span>
          </div>
          <p className="text-xs text-slate-300 mb-5 leading-relaxed">
            Click any synthetic demo persona below to explore their dashboard instantly without typing credentials:
          </p>

          <div className="space-y-2.5">
            <button
              type="button"
              onClick={() => handleQuickDemo('selvi')}
              disabled={submitting}
              className="w-full text-left bg-slate-800 hover:bg-slate-700/80 p-3 rounded-xl border border-slate-600 transition-all flex items-center justify-between cursor-pointer"
            >
              <div>
                <div className="text-sm font-bold text-white flex items-center gap-1.5">
                  <span>Selvi R</span>
                  <span className="text-[10px] bg-emerald-500/20 text-emerald-300 px-1.5 py-0.5 rounded font-mono">Worker A · Strong</span>
                </div>
                <div className="text-xs text-slate-400">Swiggy & Zomato · Bank + Payouts Reconciled · Active Loan</div>
              </div>
              <span className="text-xs font-semibold text-sky-400">Enter →</span>
            </button>

            <button
              type="button"
              onClick={() => handleQuickDemo('karthik')}
              disabled={submitting}
              className="w-full text-left bg-slate-800 hover:bg-slate-700/80 p-3 rounded-xl border border-slate-600 transition-all flex items-center justify-between cursor-pointer"
            >
              <div>
                <div className="text-sm font-bold text-white flex items-center gap-1.5">
                  <span>Karthik M</span>
                  <span className="text-[10px] bg-amber-500/20 text-amber-300 px-1.5 py-0.5 rounded font-mono">Worker B · Incomplete</span>
                </div>
                <div className="text-xs text-slate-400">Bank Statement Only · Unverified · Manual Review Grade E4</div>
              </div>
              <span className="text-xs font-semibold text-sky-400">Enter →</span>
            </button>

            <button
              type="button"
              onClick={() => handleQuickDemo('rajesh')}
              disabled={submitting}
              className="w-full text-left bg-slate-800 hover:bg-slate-700/80 p-3 rounded-xl border border-slate-600 transition-all flex items-center justify-between cursor-pointer"
            >
              <div>
                <div className="text-sm font-bold text-white flex items-center gap-1.5">
                  <span>Rajesh Kumar</span>
                  <span className="text-[10px] bg-rose-500/20 text-rose-300 px-1.5 py-0.5 rounded font-mono">Worker C · Overdue</span>
                </div>
                <div className="text-xs text-slate-400">Missed payment alert · Proposed 3-week schedule extension</div>
              </div>
              <span className="text-xs font-semibold text-sky-400">Enter →</span>
            </button>

            <div className="pt-2 border-t border-slate-700 flex gap-2">
              <button
                type="button"
                onClick={() => handleQuickDemo('lender')}
                disabled={submitting}
                className="flex-1 bg-sky-600 hover:bg-sky-500 text-white font-semibold text-xs py-2 px-3 rounded-xl text-center cursor-pointer"
              >
                🏦 Citi Underwriter
              </button>
              <button
                type="button"
                onClick={() => handleQuickDemo('admin')}
                disabled={submitting}
                className="flex-1 bg-purple-600 hover:bg-purple-500 text-white font-semibold text-xs py-2 px-3 rounded-xl text-center cursor-pointer"
              >
                ⚙️ Platform Admin
              </button>
            </div>
          </div>
        </div>

        {/* Standard Login Form */}
        <div className="lg:col-span-6 bg-white p-6 sm:p-8 rounded-2xl shadow-sm border border-slate-200">
          <h2 className="text-lg font-bold text-slate-900 mb-1">Sign in with email</h2>
          <p className="text-xs text-slate-500 mb-6">Enter your registered email and password</p>

          {error && (
            <div className="mb-4 p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-700">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Email Address</label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="e.g. selvi@gigwala.demo"
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-xl focus:outline-none focus:ring-2 focus:ring-sky-500 bg-slate-50/50"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Password</label>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-xl focus:outline-none focus:ring-2 focus:ring-sky-500 bg-slate-50/50"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full bg-slate-900 hover:bg-slate-800 text-white font-semibold text-sm py-2.5 rounded-xl shadow-sm transition-all cursor-pointer"
            >
              {submitting ? 'Authenticating...' : 'Sign In'}
            </button>
          </form>

          <div className="mt-6 pt-4 border-t border-slate-100 text-center text-xs text-slate-500">
            Don't have an account?{' '}
            <Link to="/register" className="font-semibold text-sky-600 hover:underline">
              Register as Gig Worker
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Login;
