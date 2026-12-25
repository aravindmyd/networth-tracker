import { useState, type FormEvent } from 'react';
import { useParams } from 'react-router-dom';
import { api, ApiError, errorMessage, type Asset } from '../api';
import {
  ErrorBlock,
  ErrorNote,
  Field,
  Loading,
  Notice,
  PageHead,
} from '../components/ui';
import { formatDate, formatInr, rupeesToPaise, todayISO } from '../format';
import { categoryLabel, statusLabel } from '../labels';
import { useApi } from '../useApi';

export default function AssetDetailPage() {
  const { id } = useParams<{ id: string }>();
  const assetId = Number(id);
  const validId = Number.isInteger(assetId) && assetId > 0;

  const {
    data: asset,
    loading,
    error,
    reload,
  } = useApi<Asset>(() => {
    if (!validId) return Promise.reject(new ApiError(404, 'That asset could not be found.'));
    return api.getAsset(assetId);
  }, [assetId, validId]);

  const [notice, setNotice] = useState<string | null>(null);

  function handleDone(message: string) {
    setNotice(message);
    reload();
    // Bring the refreshed summary and the confirmation into view after a form far down the page.
    window.scrollTo(0, 0);
  }

  const gain = asset ? asset.current_value_paise - asset.invested_paise : 0;
  const owners = asset ? Object.entries(asset.owner_allocations ?? {}) : [];

  return (
    <div className="page">
      <PageHead
        title={asset?.name ?? 'Asset'}
        sub={asset ? `${categoryLabel(asset.category)}, ${statusLabel(asset.status)}` : undefined}
        back={{ to: '/assets', label: 'Back to assets' }}
      />

      {notice && <Notice>{notice}</Notice>}

      {loading && !asset && !error && <Loading label="Loading asset…" />}

      {error && (
        <div className="section section-flush">
          <ErrorBlock message={error} onRetry={reload} />
        </div>
      )}

      {asset && (
        <>
          <section className="section detail-summary">
            <div className="detail-figure">
              <p className="label muted">Current value</p>
              <p className="detail-big serif fig">{formatInr(asset.current_value_paise)}</p>
              {asset.status === 'active' && (
                <p
                  className={`detail-change ${
                    gain > 0 ? 'credit' : gain < 0 ? 'debit' : 'muted'
                  }`}
                >
                  {gain === 0
                    ? 'Worth the same as invested'
                    : gain > 0
                      ? `Up ${formatInr(gain)} since purchase`
                      : `Down ${formatInr(Math.abs(gain))} since purchase`}
                </p>
              )}
            </div>

            <dl className="kv">
              <div className="kv-row">
                <dt className="muted">Category</dt>
                <dd>{categoryLabel(asset.category)}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Invested</dt>
                <dd className="fig num">{formatInr(asset.invested_paise)}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Last valued</dt>
                <dd>{asset.valuation_on ? formatDate(asset.valuation_on) : 'Not yet valued'}</dd>
              </div>
              <div className="kv-row">
                <dt className="muted">Status</dt>
                <dd>
                  <span className="tag">{statusLabel(asset.status)}</span>
                </dd>
              </div>
              {owners.length > 0 && (
                <div className="kv-row">
                  <dt className="muted">Ownership</dt>
                  <dd>{owners.map(([owner, share]) => `${owner} ${share}%`).join(', ')}</dd>
                </div>
              )}
              {asset.notes && (
                <div className="kv-row">
                  <dt className="muted">Notes</dt>
                  <dd>{asset.notes}</dd>
                </div>
              )}
            </dl>
          </section>

          {asset.status === 'sold' && (
            <p className="state-note">
              This asset is sold. Its current value is ₹0 and it no longer counts towards net
              worth.
            </p>
          )}

          {asset.status === 'archived' && (
            <p className="state-note">
              This asset is archived. It does not count towards net worth.
            </p>
          )}

          {asset.status === 'active' && (
            <div className="detail-forms">
              <ValuationForm asset={asset} onDone={handleDone} />
              <DisposalForm asset={asset} onDone={handleDone} />
            </div>
          )}
        </>
      )}
    </div>
  );
}

function ValuationForm({ asset, onDone }: { asset: Asset; onDone: (message: string) => void }) {
  const [value, setValue] = useState('');
  const [valuedOn, setValuedOn] = useState(todayISO());
  const [note, setNote] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const paise = rupeesToPaise(value);
    if (paise === null || paise < 0) {
      setError('Enter the new value in rupees, for example 650000.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.addValuation(asset.id, {
        value_paise: paise,
        ...(valuedOn ? { on: valuedOn } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      setValue('');
      setNote('');
      setValuedOn(todayISO());
      onDone(`Valuation updated to ${formatInr(paise)}.`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Update valuation</h2>
      <p className="panel-intro">
        Record what this asset is worth today. The latest valuation sets its current value.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <Field label="New value (₹)" htmlFor="valuation-value" hint={`Current value is ${formatInr(asset.current_value_paise)}.`}>
          <input
            id="valuation-value"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            placeholder="e.g. 650000"
            autoComplete="off"
          />
        </Field>
        <Field label="Valued on" htmlFor="valuation-date">
          <input
            id="valuation-date"
            className="input"
            type="date"
            value={valuedOn}
            onChange={(event) => setValuedOn(event.target.value)}
          />
        </Field>
        <Field label="Note" htmlFor="valuation-note">
          <input
            id="valuation-note"
            className="input"
            type="text"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Optional, e.g. agent estimate"
            autoComplete="off"
          />
        </Field>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={busy}>
            {busy ? 'Updating value…' : 'Update value'}
          </button>
        </div>
      </form>
    </section>
  );
}

function DisposalForm({ asset, onDone }: { asset: Asset; onDone: (message: string) => void }) {
  const [proceeds, setProceeds] = useState('');
  const [expenses, setExpenses] = useState('');
  const [soldOn, setSoldOn] = useState(todayISO());
  const [note, setNote] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const proceedsPaise = proceeds.trim() === '' ? null : rupeesToPaise(proceeds);
    if (proceedsPaise === null || proceedsPaise < 0) {
      setError('Enter the sale proceeds in rupees, for example 1200000.');
      return;
    }
    const expensesPaise = expenses.trim() === '' ? 0 : rupeesToPaise(expenses);
    if (expensesPaise === null || expensesPaise < 0) {
      setError('Enter selling expenses in rupees, or leave the field blank.');
      return;
    }
    if (!confirmed) {
      setError('Tick the confirmation to record the sale.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const result = await api.disposeAsset(asset.id, {
        proceeds_paise: proceedsPaise,
        expenses_paise: expensesPaise,
        ...(soldOn ? { on: soldOn } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      const gain = proceedsPaise - expensesPaise - result.cost_basis_paise;
      if (gain > 0) {
        onDone(`Sale recorded. Realised gain of ${formatInr(gain)}.`);
      } else if (gain < 0) {
        onDone(`Sale recorded. Realised loss of ${formatInr(Math.abs(gain))}.`);
      } else {
        onDone('Sale recorded at cost.');
      }
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section className="panel">
      <h2 className="serif">Record sale</h2>
      <p className="panel-intro">
        Selling closes this asset. Its value becomes ₹0 and it stops counting towards net worth.
      </p>
      <form className="form" onSubmit={handleSubmit} noValidate>
        <Field label="Sale proceeds (₹)" htmlFor="disposal-proceeds">
          <input
            id="disposal-proceeds"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={proceeds}
            onChange={(event) => setProceeds(event.target.value)}
            placeholder="e.g. 1200000"
            autoComplete="off"
          />
        </Field>
        <Field label="Selling expenses (₹)" htmlFor="disposal-expenses" hint="Optional. Brokerage, fees and similar costs.">
          <input
            id="disposal-expenses"
            className="input fig"
            type="text"
            inputMode="decimal"
            value={expenses}
            onChange={(event) => setExpenses(event.target.value)}
            placeholder="0"
            autoComplete="off"
          />
        </Field>
        <Field label="Sale date" htmlFor="disposal-date">
          <input
            id="disposal-date"
            className="input"
            type="date"
            value={soldOn}
            onChange={(event) => setSoldOn(event.target.value)}
          />
        </Field>
        <Field label="Note" htmlFor="disposal-note">
          <input
            id="disposal-note"
            className="input"
            type="text"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Optional"
            autoComplete="off"
          />
        </Field>
        <label className="check">
          <input
            type="checkbox"
            checked={confirmed}
            onChange={(event) => setConfirmed(event.target.checked)}
          />
          <span>I understand this marks the asset as sold and removes it from net worth.</span>
        </label>
        {error && <ErrorNote message={error} />}
        <div className="form-actions">
          <button type="submit" className="btn-quiet" disabled={busy}>
            {busy ? 'Recording sale…' : 'Record sale'}
          </button>
        </div>
      </form>
    </section>
  );
}
