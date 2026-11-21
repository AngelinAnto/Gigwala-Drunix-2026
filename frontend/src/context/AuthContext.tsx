import React, { createContext, useContext, useState, useEffect } from 'react';
import { User, api, getToken, setToken, removeToken } from '../services/api';

interface AuthContextType {
  user: User | null;
  token: string | null;
  loading: boolean;
  login: (email: string, pass: string) => Promise<void>;
  logout: () => void;
  switchDemoUser: (persona: 'selvi' | 'karthik' | 'rajesh' | 'lender' | 'admin') => Promise<void>;
}

const AuthContext = createContext<AuthContextType>({} as any);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [token, setTokenState] = useState<string | null>(getToken());
  const [loading, setLoading] = useState<boolean>(true);

  const fetchCurrentUser = async () => {
    try {
      if (!getToken()) {
        setLoading(false);
        return;
      }
      const res = await api.getMe();
      setUser(res.user);
    } catch {
      removeToken();
      setTokenState(null);
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchCurrentUser();
  }, []);

  const login = async (email: string, pass: string) => {
    setLoading(true);
    try {
      const res = await api.login(email, pass);
      setToken(res.token);
      setTokenState(res.token);
      setUser(res.user);
    } finally {
      setLoading(false);
    }
  };

  const logout = () => {
    removeToken();
    setTokenState(null);
    setUser(null);
  };

  const switchDemoUser = async (persona: 'selvi' | 'karthik' | 'rajesh' | 'lender' | 'admin') => {
    const creds: Record<string, [string, string]> = {
      selvi: ['selvi@gigwala.demo', 'Worker123!'],
      karthik: ['karthik@gigwala.demo', 'Worker123!'],
      rajesh: ['rajesh@gigwala.demo', 'Worker123!'],
      lender: ['citi.lender@gigwala.demo', 'Lender123!'],
      admin: ['admin@gigwala.demo', 'Admin123!'],
    };
    const [e, p] = creds[persona];
    await login(e, p);
  };

  return (
    <AuthContext.Provider value={{ user, token, loading, login, logout, switchDemoUser }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);
