import { Component, type ErrorInfo, type ReactNode } from 'react';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
}

/**
 * Catches render errors so one broken screen never leaves the whole app blank.
 * The ledger stays usable: reload, or go back to the dashboard.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false };

  static getDerivedStateFromError(): State {
    return { hasError: true };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Wealth Tracker UI error', error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <main className="center-page">
          <div className="center-inner">
            <p className="serif auth-brand">Wealth Tracker</p>
            <h1 className="serif center-title">Something went wrong on this screen</h1>
            <p className="muted" role="alert">
              Your data is safe. Reload the page or return to the dashboard.
            </p>
            <div className="center-action center-actions-row">
              <button type="button" className="btn" onClick={() => window.location.reload()}>
                Reload
              </button>
              <a className="btn-quiet" href="/">
                Go to dashboard
              </a>
            </div>
          </div>
        </main>
      );
    }
    return this.props.children;
  }
}
