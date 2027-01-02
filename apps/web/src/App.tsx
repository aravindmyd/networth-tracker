import { useLayoutEffect, useRef } from 'react';
import { BrowserRouter, Link, Route, Routes } from 'react-router-dom';
import { AuthProvider, RequireAuth, useAuth } from './auth';
import { ErrorBoundary } from './components/ErrorBoundary';
import { Layout } from './components/Layout';
import { OfflineNotice } from './components/OfflineNotice';
import { UpdateBanner } from './components/UpdateBanner';
import { OwnerFilterProvider } from './ownerFilter';
import AcceptInvitePage from './pages/AcceptInvite';
import AnalyticsPage from './pages/Analytics';
import AssetDetailPage from './pages/AssetDetail';
import AssetsPage from './pages/Assets';
import BusinessDetailPage from './pages/BusinessDetail';
import BusinessesPage from './pages/Businesses';
import CreditCardsPage from './pages/CreditCards';
import DashboardPage from './pages/Dashboard';
import ExpensesPage from './pages/Expenses';
import ForgotPasswordPage from './pages/ForgotPassword';
import HistoryPage from './pages/History';
import GoalsPage from './pages/Goals';
import InsurancePage from './pages/Insurance';
import LoanDetailPage from './pages/LoanDetail';
import LoansPage from './pages/Loans';
import LoginPage from './pages/Login';
import NotificationsPage from './pages/Notifications';
import OAuthConsentPage from './pages/OAuthConsent';
import RegisterPage from './pages/Register';
import ResetPasswordPage from './pages/ResetPassword';
import SettingsPage from './pages/Settings';

function NotFoundPage() {
  const { user } = useAuth();
  return (
    <main className="auth-page">
      <div className="auth-inner">
        <p className="serif auth-brand">Wealth Tracker</p>
        <h1 className="serif auth-title">Page not found</h1>
        <p className="auth-lede muted">That address does not match a page in this ledger.</p>
        <p className="auth-alt">
          <Link to={user ? '/' : '/login'} className="lnk">
            {user ? 'Go to the dashboard' : 'Go to sign in'}
          </Link>
        </p>
      </div>
    </main>
  );
}

export default function App() {
  const noticesRef = useRef<HTMLDivElement>(null);

  // Keep the sticky topbar and sidebar nestled below the notice stack instead of under it.
  useLayoutEffect(() => {
    const notices = noticesRef.current;
    if (!notices) return;
    const root = document.documentElement;
    const syncHeight = () => {
      const height = Math.ceil(notices.getBoundingClientRect().height);
      root.style.setProperty('--app-notices-height', `${height}px`);
    };
    syncHeight();
    const observer =
      typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(syncHeight);
    observer?.observe(notices);
    window.addEventListener('resize', syncHeight);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', syncHeight);
      root.style.removeProperty('--app-notices-height');
    };
  }, []);

  return (
    <BrowserRouter>
      <ErrorBoundary>
        <div className="app-notices" ref={noticesRef}>
          <OfflineNotice />
          <UpdateBanner />
        </div>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
            <Route path="/forgot-password" element={<ForgotPasswordPage />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />
            <Route path="/accept-invite" element={<AcceptInvitePage />} />
            <Route element={<RequireAuth />}>
              <Route path="/oauth/consent" element={<OAuthConsentPage />} />
              <Route
                element={
                  <OwnerFilterProvider>
                    <Layout />
                  </OwnerFilterProvider>
                }
              >
                <Route path="/" element={<DashboardPage />} />
                <Route path="/analytics" element={<AnalyticsPage />} />
                <Route path="/assets" element={<AssetsPage />} />
                <Route path="/assets/:id" element={<AssetDetailPage />} />
                <Route path="/loans" element={<LoansPage />} />
                <Route path="/loans/:id" element={<LoanDetailPage />} />
                <Route path="/insurance" element={<InsurancePage />} />
                <Route path="/businesses" element={<BusinessesPage />} />
                <Route path="/businesses/:id" element={<BusinessDetailPage />} />
                <Route path="/expenses" element={<ExpensesPage />} />
                <Route path="/credit-cards" element={<CreditCardsPage />} />
                <Route path="/goals" element={<GoalsPage />} />
                <Route path="/history" element={<HistoryPage />} />
                <Route path="/notifications" element={<NotificationsPage />} />
                <Route path="/settings" element={<SettingsPage />} />
              </Route>
            </Route>
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </AuthProvider>
      </ErrorBoundary>
    </BrowserRouter>
  );
}
