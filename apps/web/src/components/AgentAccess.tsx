import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type RefObject,
} from 'react';
import {
  api,
  errorMessage,
  type AgentToken,
  type AgentTokenCreated,
  type OAuthToken,
} from '../api';
import { formatDateTime } from '../format';
import { useApi } from '../useApi';
import { ConfirmPanel } from './ConfirmPanel';
import { ErrorBlock, ErrorNote, Field, Loading, Notice } from './ui';

const SCOPE_OPTIONS = [
  {
    value: 'wealth:read',
    label: 'Read',
    description: 'Net worth, assets, loans, policies, history and reports.',
  },
  {
    value: 'wealth:write',
    label: 'Write',
    description: 'Create and update records in the household ledger.',
  },
] as const;

type ConfirmTarget =
  | {
      type: 'oauth-token';
      id: number;
      clientName: string;
      kind: string;
    }
  | {
      type: 'oauth-client';
      clientId: string;
      clientName: string;
      count: number;
    }
  | {
      type: 'agent-token';
      id: number;
      name: string;
    };

function clientLabel(name: string | null, id: string): string {
  return name?.trim() || id;
}

function tokenKindLabel(kind: string): string {
  if (kind === 'access') return 'Access token';
  if (kind === 'refresh') return 'Refresh token';
  return kind;
}

function oauthStatus(token: OAuthToken): 'Active' | 'Revoked' | 'Expired' {
  if (token.revoked) return 'Revoked';
  if (token.active) return 'Active';
  return 'Expired';
}

function RevokeConfirmPanel({
  title,
  children,
  confirmLabel,
  busyLabel,
  busy,
  error,
  onConfirm,
  onCancel,
  returnFocusRef,
}: {
  title: string;
  children: string;
  confirmLabel: string;
  busyLabel: string;
  busy: boolean;
  error: string | null;
  onConfirm: () => void;
  onCancel: () => void;
  returnFocusRef: RefObject<HTMLElement | null>;
}) {
  return (
    <ConfirmPanel
      title={title}
      headingLevel={3}
      onCancel={onCancel}
      busy={busy}
      returnFocusRef={returnFocusRef}
    >
      <p className="panel-intro">{children}</p>
      {error && <ErrorNote message={error} />}
      <div className="form-actions">
        <button
          type="button"
          className="btn btn-danger"
          onClick={onConfirm}
          disabled={busy}
        >
          {busy ? busyLabel : confirmLabel}
        </button>
        <button
          type="button"
          className="btn-quiet"
          onClick={onCancel}
          disabled={busy}
        >
          Cancel
        </button>
      </div>
    </ConfirmPanel>
  );
}

export function AgentAccessSection({
  isOwner = true,
}: {
  isOwner?: boolean;
} = {}) {
  const { data: oauthTokens, loading: oauthLoading, error: oauthError, reload: reloadOAuth } =
    useApi<OAuthToken[]>(() => api.listOAuthTokens(), []);
  const { data: agentTokens, loading: agentLoading, error: agentError, reload: reloadAgent } =
    useApi<AgentToken[]>(
      () => (isOwner ? api.listAgentTokens() : Promise.resolve([])),
      [isOwner],
    );

  const [confirm, setConfirm] = useState<ConfirmTarget | null>(null);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [oauthNotice, setOauthNotice] = useState<string | null>(null);
  const [agentNotice, setAgentNotice] = useState<string | null>(null);
  const [agentFormError, setAgentFormError] = useState<string | null>(null);

  const [name, setName] = useState('');
  const [scopes, setScopes] = useState<string[]>(['wealth:read']);
  const [creating, setCreating] = useState(false);
  const [createdToken, setCreatedToken] = useState<AgentTokenCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [mcpCopied, setMcpCopied] = useState(false);
  const [oauthIssuer, setOauthIssuer] = useState<string | null>(null);

  const oauthHeadingRef = useRef<HTMLHeadingElement>(null);
  const agentHeadingRef = useRef<HTMLHeadingElement>(null);
  const secretInputRef = useRef<HTMLInputElement>(null);
  const triggerRef = useRef<HTMLElement | null>(null);

  const mcpEndpoint = `${window.location.origin}/mcp/`;

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const res = await fetch('/.well-known/oauth-authorization-server', {
          credentials: 'same-origin',
        });
        if (!res.ok) return;
        const data = (await res.json()) as { issuer?: unknown };
        if (active && typeof data.issuer === 'string' && data.issuer.trim()) {
          setOauthIssuer(data.issuer.trim().replace(/\/+$/, ''));
        }
      } catch {
        // Quietly ignore discovery fetch errors in Settings.
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const oauthIssuerMismatch = useMemo(() => {
    if (!oauthIssuer) return null;
    try {
      const advertisedOrigin = new URL(oauthIssuer).origin;
      if (advertisedOrigin !== window.location.origin) {
        return { issuer: oauthIssuer, origin: window.location.origin };
      }
    } catch {
      if (oauthIssuer !== window.location.origin) {
        return { issuer: oauthIssuer, origin: window.location.origin };
      }
    }
    return null;
  }, [oauthIssuer]);

  useEffect(() => {
    if (!createdToken) return;
    const frame = window.requestAnimationFrame(() => {
      secretInputRef.current?.scrollIntoView({ block: 'nearest' });
      secretInputRef.current?.focus();
      secretInputRef.current?.select();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [createdToken]);

  const groupedOAuth = useMemo(() => {
    const groups = new Map<
      string,
      { clientId: string; clientName: string; tokens: OAuthToken[] }
    >();
    for (const token of oauthTokens ?? []) {
      const existing = groups.get(token.client_id);
      if (existing) {
        existing.tokens.push(token);
      } else {
        groups.set(token.client_id, {
          clientId: token.client_id,
          clientName: clientLabel(token.client_name, token.client_id),
          tokens: [token],
        });
      }
    }
    return [...groups.values()].sort((left, right) =>
      left.clientName.localeCompare(right.clientName, undefined, { sensitivity: 'base' }),
    );
  }, [oauthTokens]);

  const sortedAgentTokens = useMemo(
    () =>
      [...(agentTokens ?? [])].sort(
        (left, right) => Number(right.active) - Number(left.active) || right.id - left.id,
      ),
    [agentTokens],
  );

  function askOAuthToken(token: OAuthToken) {
    if (actionBusy !== null) return;
    setActionError(null);
    setOauthNotice(null);
    setAgentNotice(null);
    setConfirm({
      type: 'oauth-token',
      id: token.id,
      clientName: clientLabel(token.client_name, token.client_id),
      kind: token.kind,
    });
  }

  function askOAuthClient(
    clientId: string,
    clientName: string,
    count: number,
  ) {
    if (actionBusy !== null) return;
    setActionError(null);
    setOauthNotice(null);
    setAgentNotice(null);
    setConfirm({ type: 'oauth-client', clientId, clientName, count });
  }

  function askAgentToken(token: AgentToken) {
    if (actionBusy !== null) return;
    setActionError(null);
    setOauthNotice(null);
    setAgentNotice(null);
    setConfirm({ type: 'agent-token', id: token.id, name: token.name });
  }

  function cancelConfirm() {
    if (actionBusy !== null) return;
    setConfirm(null);
    setActionError(null);
  }

  async function confirmRevoke() {
    if (!confirm || actionBusy !== null) return;
    const target = confirm;
    const key =
      target.type === 'oauth-token'
        ? `oauth-token:${target.id}`
        : target.type === 'oauth-client'
          ? `oauth-client:${target.clientId}`
          : `agent-token:${target.id}`;
    setActionBusy(key);
    setActionError(null);
    setOauthNotice(null);
    setAgentNotice(null);
    try {
      if (target.type === 'oauth-token') {
        await api.revokeOAuthToken(target.id);
        setOauthNotice(
          `OAuth access for ${target.clientName} revoked. That grant's access and refresh tokens are no longer valid.`,
        );
        setConfirm(null);
        reloadOAuth();
        window.requestAnimationFrame(() => oauthHeadingRef.current?.focus());
      } else if (target.type === 'oauth-client') {
        await api.revokeOAuthClientTokens(target.clientId);
        setOauthNotice(
          `All OAuth access for ${target.clientName} revoked (${target.count} active ${target.count === 1 ? 'token' : 'tokens'}).`,
        );
        setConfirm(null);
        reloadOAuth();
        window.requestAnimationFrame(() => oauthHeadingRef.current?.focus());
      } else {
        await api.revokeAgentToken(target.id);
        setAgentNotice(`Agent token “${target.name}” revoked. Clients using it will receive 401.`);
        setConfirm(null);
        reloadAgent();
        window.requestAnimationFrame(() => agentHeadingRef.current?.focus());
      }
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setActionBusy(null);
    }
  }

  function toggleScope(scope: string) {
    setAgentFormError(null);
    setScopes((previous) =>
      previous.includes(scope)
        ? previous.filter((item) => item !== scope)
        : [...previous, scope],
    );
  }

  async function handleCreateAgentToken(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (creating) return;
    setAgentFormError(null);
    setAgentNotice(null);
    setOauthNotice(null);
    setActionError(null);
    const trimmed = name.trim();
    if (!trimmed) {
      setAgentFormError('Enter a name for this agent token.');
      return;
    }
    if (scopes.length === 0) {
      setAgentFormError('Choose at least one scope.');
      return;
    }
    setCreating(true);
    try {
      const created = await api.createAgentToken({ name: trimmed, scopes });
      setCreatedToken(created);
      setCopied(false);
      setName('');
      setScopes(['wealth:read']);
      setAgentNotice(`Agent token “${created.name}” created.`);
      reloadAgent();
    } catch (err) {
      setAgentFormError(errorMessage(err));
    } finally {
      setCreating(false);
    }
  }

  async function copyCreatedToken() {
    if (!createdToken) return;
    try {
      await navigator.clipboard.writeText(createdToken.token);
      setCopied(true);
    } catch {
      setCopied(false);
      setAgentFormError(
        'Could not copy automatically. Select the token field and copy it manually.',
      );
    }
  }

  async function copyMcpEndpoint() {
    try {
      await navigator.clipboard.writeText(mcpEndpoint);
      setMcpCopied(true);
    } catch {
      setMcpCopied(false);
    }
  }

  return (
    <section className="section" id="agent">
      <h2 className="serif" tabIndex={-1}>Agent access</h2>
      <p className="section-intro muted">
        {isOwner
          ? 'Connect AI agents to this household through the Model Context Protocol (MCP) or the REST API. Review and revoke MCP OAuth grants, and create scoped REST agent tokens that are shown in full only once.'
          : 'Review and revoke the MCP OAuth grants approved for your account.'}
      </p>

      {oauthIssuerMismatch && (
        <ErrorNote
          message={`MCP OAuth URL mismatch: the server advertises ${oauthIssuerMismatch.issuer}, but you are viewing ${oauthIssuerMismatch.origin}. OAuth sign-in links from MCP clients may fail (for example pointing to localhost). Set WT_PUBLIC_BASE_URL=${oauthIssuerMismatch.origin} in .env and restart the server.`}
        />
      )}

      <dl className="kv settings-kv agent-endpoints">
        <div className="kv-row">
          <dt className="muted">MCP endpoint</dt>
          <dd className="fig break">
            <span>{mcpEndpoint}</span>{' '}
            <button
              type="button"
              className="lnk-btn btn-sm"
              onClick={() => void copyMcpEndpoint()}
            >
              {mcpCopied ? 'Copied' : 'Copy'}
            </button>
          </dd>
        </div>
        <div className="kv-row">
          <dt className="muted">MCP authentication</dt>
          <dd>
            OAuth 2.1 (browser consent, recommended) or static{' '}
            <code>WT_MCP_AUTH_TOKEN</code> from <code>.env</code>. REST agent tokens (
            <code>wt_agent_*</code>) below are for <code>/api/v1</code> only, not{' '}
            <code>/mcp/</code>.
          </dd>
        </div>
        <div className="kv-row">
          <dt className="muted">REST API endpoint</dt>
          <dd className="fig break">{window.location.origin}/api/v1</dd>
        </div>
        <div className="kv-row">
          <dt className="muted">REST authentication</dt>
          <dd>
            <code>Authorization: Bearer &lt;agent token&gt;</code>, scoped to{' '}
            <code>wealth:read</code> / <code>wealth:write</code>
          </dd>
        </div>
      </dl>
      <p className="hint agent-note">
        Agent-written entries appear in the activity feed with an agent marker such as{' '}
        <span className="agent">Claude, agent</span>. Agent tokens cannot manage tokens,
        OAuth grants or backups, and cannot access another household.
      </p>

      <div className="agent-block" aria-labelledby="agent-oauth-heading">
        <div className="agent-block-head">
          <div>
            <h3 className="serif form-subhead" id="agent-oauth-heading" ref={oauthHeadingRef} tabIndex={-1}>
              MCP OAuth grants
            </h3>
            <p>
              Clients you approved through OAuth 2.1 consent. Revoking a token revokes its
              access + refresh token pair; revoking a client disconnects all of its grants.
            </p>
          </div>
        </div>

        {oauthNotice && <Notice>{oauthNotice}</Notice>}
        {oauthError && !oauthLoading && (
          <ErrorBlock message={oauthError} onRetry={reloadOAuth} />
        )}
        {oauthLoading && oauthTokens === null ? (
          <Loading label="Loading OAuth grants…" />
        ) : oauthTokens === null ? null : groupedOAuth.length === 0 ? (
          <p className="muted agent-empty">
            No OAuth grants yet. When an MCP client asks for access through OAuth 2.1, its
            grants will appear here after you approve the consent screen.
          </p>
        ) : (
          <div className="agent-groups">
            {groupedOAuth.map((group) => {
              const activeTokens = group.tokens.filter((token) => token.active);
              const activeScopes = Array.from(
                new Set(activeTokens.flatMap((token) => token.scopes)),
              );
              const grantedScopes = Array.from(
                new Set(group.tokens.flatMap((token) => token.scopes)),
              );
              const clientScopes = activeTokens.length > 0 ? activeScopes : grantedScopes;
              return (
                <div className="card agent-client" key={group.clientId}>
                  <div className="agent-client-head">
                    <div className="row-main">
                      <div className="agent-client-title">
                        <h4>{group.clientName}</h4>
                        {activeTokens.length > 0 ? (
                          <span className="tag session-tag-current">
                            {activeTokens.length} active{' '}
                            {activeTokens.length === 1 ? 'token' : 'tokens'}
                          </span>
                        ) : (
                          <span className="tag agent-tag-revoked">No active tokens</span>
                        )}
                      </div>
                      <div className="agent-client-id">
                        Client ID: <span className="fig break">{group.clientId}</span>
                      </div>
                      <div className="agent-chips agent-client-scopes">
                        <span className="small muted">
                          {activeTokens.length > 0
                            ? 'Active scopes:'
                            : 'Previously granted scopes:'}
                        </span>
                        {clientScopes.map((scope) => (
                          <span className="agent-chip" key={scope}>
                            {scope}
                          </span>
                        ))}
                      </div>
                    </div>
                    {activeTokens.length > 0 && (
                      <button
                        type="button"
                        className="btn-quiet btn-sm"
                        onClick={(event) => {
                          triggerRef.current = event.currentTarget;
                          askOAuthClient(
                            group.clientId,
                            group.clientName,
                            activeTokens.length,
                          );
                        }}
                        disabled={actionBusy !== null}
                        aria-label={`Revoke all OAuth tokens for ${group.clientName}`}
                      >
                        Revoke all
                      </button>
                    )}
                  </div>

                  <div className="agent-token-list">
                    {group.tokens.map((token) => {
                      const status = oauthStatus(token);
                      const inactive = status !== 'Active';
                      return (
                        <div
                          className={`agent-token-row${inactive ? ' agent-token-inactive' : ''}`}
                          key={token.id}
                        >
                          <div className="row-main">
                            <div className="agent-token-title">
                              <span>{tokenKindLabel(token.kind)}</span>
                              <span
                                className={`tag${
                                  status === 'Active'
                                    ? ' session-tag-current'
                                    : status === 'Revoked'
                                      ? ' agent-tag-revoked'
                                      : ''
                                }`}
                              >
                                {status}
                              </span>
                              <span className="agent-chips">
                                {token.scopes.map((scope) => (
                                  <span className="agent-chip" key={scope}>
                                    {scope}
                                  </span>
                                ))}
                              </span>
                            </div>
                            <div className="agent-token-meta">
                              Token #{token.id} · Created {formatDateTime(token.created_at)} ·
                              Expires {formatDateTime(token.expires_at)}
                            </div>
                            <div className="agent-token-meta">
                              Last used{' '}
                              {token.last_used_at
                                ? formatDateTime(token.last_used_at)
                                : 'Never'}
                              {token.revoked_at
                                ? ` · Revoked ${formatDateTime(token.revoked_at)}`
                                : ''}
                            </div>
                          </div>
                          <div className="agent-token-action">
                            {token.active && (
                              <button
                                type="button"
                                className="lnk-btn"
                                onClick={(event) => {
                                  triggerRef.current = event.currentTarget;
                                  askOAuthToken(token);
                                }}
                                disabled={actionBusy !== null}
                                aria-label={`Revoke ${tokenKindLabel(token.kind).toLowerCase()} for ${group.clientName}`}
                              >
                                Revoke
                              </button>
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {confirm && (confirm.type === 'oauth-token' || confirm.type === 'oauth-client') && (
          <RevokeConfirmPanel
            title={
              confirm.type === 'oauth-client'
                ? `Revoke all OAuth tokens for ${confirm.clientName}?`
                : `Revoke ${tokenKindLabel(confirm.kind).toLowerCase()} for ${confirm.clientName}?`
            }
            confirmLabel={
              confirm.type === 'oauth-client' ? 'Revoke all tokens' : 'Revoke token'
            }
            busyLabel="Revoking…"
            busy={actionBusy !== null}
            error={actionError}
            onConfirm={() => void confirmRevoke()}
            onCancel={cancelConfirm}
            returnFocusRef={triggerRef}
          >
            {confirm.type === 'oauth-client'
              ? `All ${confirm.count} active ${confirm.count === 1 ? 'token' : 'tokens'} for this client will stop working immediately.`
              : 'This token’s access and refresh pair will stop working immediately.'}
          </RevokeConfirmPanel>
        )}
      </div>

      {isOwner ? (
        <div className="agent-block" aria-labelledby="agent-tokens-heading">
        <div className="agent-block-head">
          <div>
            <h3 className="serif form-subhead" id="agent-tokens-heading">
              REST agent tokens
            </h3>
            <p>
              Hashed bearer tokens for scripts and agents calling <code>/api/v1</code>. Read
              tokens can only use safe GET endpoints; write tokens can also create and update
              records. The full token is displayed once at creation.
            </p>
          </div>
        </div>

        {agentNotice && <Notice>{agentNotice}</Notice>}
        {agentError && !agentLoading && (
          <ErrorBlock message={agentError} onRetry={reloadAgent} />
        )}

        {createdToken && (
          <div className="card agent-secret" role="region" aria-labelledby="agent-secret-title">
            <div className="agent-secret-head">
              <div>
                <h4 id="agent-secret-title">Copy your new agent token</h4>
                <p className="agent-secret-warning">
                  This is the only time the full token is shown. Store it securely. You cannot
                  retrieve it again.
                </p>
              </div>
              <button
                type="button"
                className="btn-quiet btn-sm"
                onClick={() => {
                  setCreatedToken(null);
                  setCopied(false);
                  setAgentFormError(null);
                }}
              >
                I have saved it
              </button>
            </div>
            <div className="agent-chips">
              {createdToken.scopes.map((scope) => (
                <span className="agent-chip" key={scope}>
                  {scope}
                </span>
              ))}
            </div>
            <div className="agent-secret-value">
              <input
                ref={secretInputRef}
                className="input agent-secret-input"
                type="text"
                readOnly
                value={createdToken.token}
                aria-label={`Token for ${createdToken.name}`}
                onFocus={(event) => event.currentTarget.select()}
                spellCheck={false}
                autoComplete="off"
              />
              <button
                type="button"
                className="btn"
                onClick={() => void copyCreatedToken()}
              >
                {copied ? 'Copied' : 'Copy token'}
              </button>
            </div>
            <p className="hint">
              Send it as <code>Authorization: Bearer &lt;token&gt;</code> to{' '}
              <code>/api/v1</code>. {createdToken.name} can be revoked below at any time.
            </p>
          </div>
        )}

        <form
          className="card form agent-form"
          onSubmit={handleCreateAgentToken}
          noValidate
        >
          <Field
            label="Token name"
            htmlFor="agent-token-name"
            hint="For example “Claude REST” or “monthly report script”."
          >
            <input
              id="agent-token-name"
              className="input"
              type="text"
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                setAgentFormError(null);
              }}
              maxLength={120}
              placeholder="e.g. Claude REST"
              autoComplete="off"
              disabled={creating}
            />
          </Field>
          <fieldset className="agent-scope-fieldset">
            <legend className="field-label">Scopes</legend>
            <div className="agent-scopes">
              {SCOPE_OPTIONS.map((option) => (
                <label className="owner-check agent-scope-option" key={option.value}>
                  <input
                    type="checkbox"
                    checked={scopes.includes(option.value)}
                    onChange={() => toggleScope(option.value)}
                    disabled={creating}
                  />
                  <span className="agent-scope-copy">
                    <span>
                      {option.label} <span className="agent-chip">{option.value}</span>
                    </span>
                    <small>{option.description}</small>
                  </span>
                </label>
              ))}
            </div>
            <p className="hint">
              Defaults to read-only. Add write only when the agent needs to change records.
            </p>
          </fieldset>
          {agentFormError && <ErrorNote message={agentFormError} />}
          <div className="form-actions">
            <button type="submit" className="btn" disabled={creating}>
              {creating ? 'Creating token…' : 'Create agent token'}
            </button>
          </div>
        </form>

        {agentLoading && agentTokens === null ? (
          <Loading label="Loading agent tokens…" />
        ) : agentTokens === null ? null : sortedAgentTokens.length === 0 ? (
          <p className="muted agent-empty">
            No agent tokens yet. Create one above to call the REST API with a bearer token.
          </p>
        ) : (
          <div className="ledger agent-list">
            {sortedAgentTokens.map((token) => (
              <div
                className={`row agent-token-row${token.revoked ? ' agent-token-inactive' : ''}`}
                key={token.id}
              >
                <div className="row-main">
                  <div className="agent-token-title">
                    <span>{token.name}</span>
                    <span
                      className={`tag${
                        token.revoked ? ' agent-tag-revoked' : ' session-tag-current'
                      }`}
                    >
                      {token.revoked ? 'Revoked' : 'Active'}
                    </span>
                    <span className="agent-chips">
                      {token.scopes.map((scope) => (
                        <span className="agent-chip" key={scope}>
                          {scope}
                        </span>
                      ))}
                    </span>
                  </div>
                  <div className="agent-token-meta">
                    Token #{token.id} · Last used{' '}
                    {token.last_used_at ? formatDateTime(token.last_used_at) : 'Never'}
                  </div>
                </div>
                <div className="agent-token-action">
                  {!token.revoked && (
                    <button
                      type="button"
                      className="lnk-btn"
                      onClick={(event) => {
                        triggerRef.current = event.currentTarget;
                        askAgentToken(token);
                      }}
                      disabled={actionBusy !== null}
                      aria-label={`Revoke agent token ${token.name}`}
                    >
                      Revoke
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}

        {confirm && confirm.type === 'agent-token' && (
          <RevokeConfirmPanel
            title={`Revoke agent token “${confirm.name}”?`}
            confirmLabel="Revoke token"
            busyLabel="Revoking…"
            busy={actionBusy !== null}
            error={actionError}
            onConfirm={() => void confirmRevoke()}
            onCancel={cancelConfirm}
            returnFocusRef={triggerRef}
          >
            Any client using this token will immediately receive 401 responses. This cannot be
            undone.
          </RevokeConfirmPanel>
        )}
      </div>
      ) : (
        <p className="hint agent-note">
          REST agent tokens can be created and managed by household admins only.
        </p>
      )}

    </section>
  );
}
