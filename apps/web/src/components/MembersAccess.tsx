import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from 'react';
import {
  api,
  errorMessage,
  type HouseholdInvite,
  type HouseholdInviteCreated,
  type HouseholdUser,
} from '../api';
import { useAuth } from '../auth';
import { formatDateTime } from '../format';
import {
  inviteEmailSummary,
  isValidEmail,
  resolveInviteLink,
} from '../invite';
import { roleLabel } from '../labels';
import { useApi } from '../useApi';
import { ConfirmPanel } from './ConfirmPanel';
import { ErrorBlock, ErrorNote, Field, Loading, Notice } from './ui';

type ConfirmTarget =
  | { kind: 'role'; user: HouseholdUser; role: 'owner' | 'member' }
  | { kind: 'deactivate'; user: HouseholdUser }
  | { kind: 'reactivate'; user: HouseholdUser }
  | { kind: 'revoke-sessions'; user: HouseholdUser }
  | { kind: 'revoke-invite'; invite: HouseholdInvite };

function busyLabelFor(target: ConfirmTarget): string {
  if (target.kind === 'role') return 'Saving…';
  if (target.kind === 'deactivate') return 'Deactivating…';
  if (target.kind === 'reactivate') return 'Reactivating…';
  if (target.kind === 'revoke-sessions') return 'Revoking…';
  return 'Revoking…';
}

function confirmLabelFor(target: ConfirmTarget): string {
  if (target.kind === 'role') {
    return target.role === 'owner' ? 'Make household admin' : 'Make standard member';
  }
  if (target.kind === 'deactivate') return 'Deactivate';
  if (target.kind === 'reactivate') return 'Reactivate';
  if (target.kind === 'revoke-sessions') return 'Revoke sessions';
  return 'Revoke invite';
}

function confirmTitleFor(target: ConfirmTarget): string {
  if (target.kind === 'role') {
    return target.role === 'owner'
      ? `Make ${target.user.email} a household admin?`
      : `Change ${target.user.email} to standard member?`;
  }
  if (target.kind === 'deactivate') return `Deactivate ${target.user.email}?`;
  if (target.kind === 'reactivate') return `Reactivate ${target.user.email}?`;
  if (target.kind === 'revoke-sessions') return `Revoke sessions for ${target.user.email}?`;
  return `Revoke invite for ${target.invite.email}?`;
}

function confirmDescriptionFor(target: ConfirmTarget, currentUserId: number | undefined): string {
  if (target.kind === 'role') {
    return target.role === 'owner'
      ? 'They will be able to manage household settings, members, invites, imports/exports and agent access.'
      : 'They will keep access to the shared ledger but lose household administration access.';
  }
  if (target.kind === 'deactivate') {
    return 'They will be signed out on every device and their OAuth grants and pending codes will be revoked. Their past ledger entries stay unchanged.';
  }
  if (target.kind === 'reactivate') {
    return 'They will be able to sign in again. Previously revoked sessions stay signed out.';
  }
  if (target.kind === 'revoke-sessions') {
    return target.user.id === currentUserId
      ? 'All of your signed-in devices and OAuth grants will be signed out immediately, including this session.'
      : 'All of their signed-in devices and OAuth grants will be signed out immediately.';
  }
  return 'The invite link will stop working immediately.';
}

export function MembersAccessSection({ isOwner }: { isOwner: boolean }) {
  if (!isOwner) {
    return (
      <section className="section" id="members">
        <h2 className="serif" tabIndex={-1}>Members &amp; access</h2>
        <p className="section-intro muted">
          Each person with sign-in access has their own login account and shares the same
          household ledger. Only household admins can invite users or change access roles.
        </p>
        <p className="muted">
          You can manage your own password, sessions and MCP OAuth grants in the sections below.
        </p>
      </section>
    );
  }
  return <OwnerMembersAccess />;
}

function OwnerMembersAccess() {
  const { user: currentUser, refresh } = useAuth();
  const {
    data: users,
    loading: usersLoading,
    error: usersError,
    reload: reloadUsers,
  } = useApi<HouseholdUser[]>(() => api.listHouseholdUsers(), []);
  const {
    data: invites,
    loading: invitesLoading,
    error: invitesError,
    reload: reloadInvites,
  } = useApi<HouseholdInvite[]>(() => api.listHouseholdInvites(), []);

  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<'owner' | 'member'>('member');
  const [inviteBusy, setInviteBusy] = useState(false);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [createdInvite, setCreatedInvite] = useState<HouseholdInviteCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState<string | null>(null);

  const [notice, setNotice] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<ConfirmTarget | null>(null);
  const [actionBusy, setActionBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const headingRef = useRef<HTMLHeadingElement>(null);
  const actionTriggerRef = useRef<HTMLElement | null>(null);
  const linkInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!createdInvite) return;
    const frame = window.requestAnimationFrame(() => {
      linkInputRef.current?.scrollIntoView({ block: 'nearest' });
      linkInputRef.current?.focus();
      linkInputRef.current?.select();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [createdInvite]);

  const activeOwners = (users ?? []).filter(
    (member) => member.active && member.role === 'owner',
  ).length;

  function askAction(target: ConfirmTarget) {
    if (actionBusy !== null) return;
    setNotice(null);
    setActionError(null);
    setConfirm(target);
  }

  function cancelConfirm() {
    if (actionBusy !== null) return;
    setConfirm(null);
    setActionError(null);
  }

  async function handleCreateInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inviteBusy) return;
    setInviteError(null);
    setNotice(null);
    const trimmed = inviteEmail.trim();
    if (!isValidEmail(trimmed)) {
      setInviteError('Enter a valid email address.');
      return;
    }
    setInviteBusy(true);
    try {
      const created = await api.createHouseholdInvite({ email: trimmed, role: inviteRole });
      setCreatedInvite(created);
      setCopied(false);
      setCopyError(null);
      setInviteEmail('');
      setInviteRole('member');
      setNotice(`Invite created for ${created.email}.`);
      reloadInvites();
    } catch (err) {
      setInviteError(errorMessage(err));
    } finally {
      setInviteBusy(false);
    }
  }

  async function copyInviteLink() {
    if (!createdInvite) return;
    const link = resolveInviteLink(window.location.origin, createdInvite);
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      setCopyError(null);
    } catch {
      setCopied(false);
      setCopyError('Could not copy automatically. Select the link and copy it manually.');
    }
  }

  async function confirmAction() {
    if (!confirm || actionBusy !== null) return;
    const target = confirm;
    setActionBusy(target.kind);
    setActionError(null);
    setNotice(null);
    try {
      if (target.kind === 'role') {
        const updated = await api.updateHouseholdUser(target.user.id, { role: target.role });
        setNotice(`${updated.email} is now a ${roleLabel(updated.role).toLowerCase()}.`);
        if (target.user.id === currentUser?.id) {
          // Refresh AuthContext so owner-only UI hides immediately after self-demotion.
          await refresh();
        }
        reloadUsers();
      } else if (target.kind === 'deactivate') {
        const updated = await api.updateHouseholdUser(target.user.id, { active: false });
        setNotice(`${updated.email} deactivated and signed out.`);
        reloadUsers();
      } else if (target.kind === 'reactivate') {
        const updated = await api.updateHouseholdUser(target.user.id, { active: true });
        setNotice(`${updated.email} reactivated.`);
        reloadUsers();
      } else if (target.kind === 'revoke-sessions') {
        const result = await api.revokeHouseholdUserSessions(target.user.id);
        setNotice(
          `Revoked ${result.sessions_revoked} session${result.sessions_revoked === 1 ? '' : 's'} for ${target.user.email}.`,
        );
        reloadUsers();
      } else {
        await api.revokeHouseholdInvite(target.invite.id);
        setNotice(`Invite for ${target.invite.email} revoked.`);
        if (createdInvite?.id === target.invite.id) {
          setCreatedInvite(null);
          setCopied(false);
          setCopyError(null);
        }
        reloadInvites();
      }
      setConfirm(null);
      window.requestAnimationFrame(() => headingRef.current?.focus());
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setActionBusy(null);
    }
  }

  const inviteLink = createdInvite
    ? resolveInviteLink(window.location.origin, createdInvite)
    : '';

  return (
    <section className="section" id="members">
      <h2 ref={headingRef} tabIndex={-1} className="serif">
        Members &amp; access
      </h2>
      <p className="section-intro muted">
        Invite people who need their own login account for this household. Standard members share
        the household ledger and day-to-day financial tools; household admins also manage
        household settings, invites, access roles, backups and agent access. (Family members
        for allocating assets and loans are managed separately in Family members and do not need
        a login.) Invite links are single-use and only a hash is stored on the server.
      </p>

      {notice && <Notice>{notice}</Notice>}

      {createdInvite && (
        <div className="card agent-secret" role="region" aria-labelledby="invite-created-title">
          <div className="agent-secret-head">
            <div>
              <h4 id="invite-created-title">One-time invite link for {createdInvite.email}</h4>
              <p className="agent-secret-warning">
                Copy this link now and share it with {createdInvite.email}. It is shown only once
                and expires {formatDateTime(createdInvite.expires_at)}.
              </p>
            </div>
            <button
              type="button"
              className="btn-quiet btn-sm"
              onClick={() => {
                setCreatedInvite(null);
                setCopied(false);
                setCopyError(null);
              }}
            >
              I have saved it
            </button>
          </div>
          <p className="hint">{inviteEmailSummary(createdInvite)}</p>
          <div className="agent-secret-value">
            <input
              ref={linkInputRef}
              className="input agent-secret-input"
              type="text"
              readOnly
              value={inviteLink}
              aria-label={`One-time invite link for ${createdInvite.email}`}
              onFocus={(event) => event.currentTarget.select()}
              spellCheck={false}
              autoComplete="off"
            />
            <button type="button" className="btn" onClick={() => void copyInviteLink()}>
              {copied ? 'Copied' : 'Copy link'}
            </button>
          </div>
          {copyError && <ErrorNote message={copyError} />}
        </div>
      )}

      <form className="card form members-invite-form" onSubmit={handleCreateInvite} noValidate>
        <h3 className="serif form-subhead">Invite a user</h3>
        <div className="form-grid members-invite-fields">
          <Field
            label="Email"
            htmlFor="member-invite-email"
            hint="They will create a separate login with this email."
          >
            <input
              id="member-invite-email"
              className="input"
              type="email"
              autoComplete="off"
              maxLength={254}
              spellCheck={false}
              autoCapitalize="none"
              value={inviteEmail}
              onChange={(event) => {
                setInviteEmail(event.target.value);
                setInviteError(null);
              }}
              placeholder="member@example.com"
              disabled={inviteBusy}
            />
          </Field>
          <Field label="Access role" htmlFor="member-invite-role">
            <select
              id="member-invite-role"
              className="input"
              value={inviteRole}
              onChange={(event) =>
                setInviteRole(event.target.value === 'owner' ? 'owner' : 'member')
              }
              disabled={inviteBusy}
            >
              <option value="member">Standard member — shared ledger access</option>
              <option value="owner">Household admin — also manages settings, access and backups</option>
            </select>
          </Field>
        </div>
        {inviteError && <ErrorNote message={inviteError} />}
        <div className="form-actions">
          <button type="submit" className="btn" disabled={inviteBusy}>
            {inviteBusy ? 'Creating invite…' : 'Create invite'}
          </button>
        </div>
      </form>

      <div className="members-block" aria-labelledby="members-users-heading">
        <h3 className="serif form-subhead" id="members-users-heading">
          Household users
        </h3>
        {usersError && !usersLoading && (
          <ErrorBlock message={usersError} onRetry={reloadUsers} />
        )}
        {usersLoading && users === null ? (
          <Loading label="Loading household users…" />
        ) : users === null ? null : users.length === 0 ? (
          <p className="muted">No users found.</p>
        ) : (
          <div className="ledger members-list">
            {users.map((member) => {
              const isSelf = member.id === currentUser?.id;
              const lastActiveOwner =
                member.active && member.role === 'owner' && activeOwners <= 1;
              const nextRole: 'owner' | 'member' =
                member.role === 'owner' ? 'member' : 'owner';
              return (
                <div className="row member-row" key={member.id}>
                  <div className="row-main">
                    <div className="member-title-row">
                      <span className="row-title">{member.name || member.email}</span>
                      <span className="tag">{roleLabel(member.role)}</span>
                      <span
                        className={`tag${
                          member.active ? ' session-tag-current' : ' agent-tag-revoked'
                        }`}
                      >
                        {member.active ? 'Active' : 'Inactive'}
                      </span>
                      {isSelf && <span className="tag">You</span>}
                    </div>
                    <div className="row-meta muted">{member.email}</div>
                    <div className="row-meta muted">
                      Last sign-in{' '}
                      {member.last_login_at ? formatDateTime(member.last_login_at) : 'Never'} ·
                      Added {formatDateTime(member.created_at)}
                    </div>
                  </div>
                  <div className="member-actions">
                    <button
                      type="button"
                      className="lnk-btn"
                      onClick={(event) => {
                        actionTriggerRef.current = event.currentTarget;
                        askAction({ kind: 'role', user: member, role: nextRole });
                      }}
                      disabled={
                        actionBusy !== null ||
                        (member.role === 'owner' && member.active && activeOwners <= 1)
                      }
                      title={
                        member.role === 'owner' && member.active && activeOwners <= 1
                          ? 'At least one active household admin is required'
                          : undefined
                      }
                      aria-label={
                        nextRole === 'owner'
                          ? `Make ${member.email} a household admin`
                          : `Make ${member.email} a standard member`
                      }
                    >
                      {nextRole === 'owner' ? 'Make household admin' : 'Make standard member'}
                    </button>
                    {member.active ? (
                      <button
                        type="button"
                        className="lnk-btn"
                        onClick={(event) => {
                          actionTriggerRef.current = event.currentTarget;
                          askAction({ kind: 'deactivate', user: member });
                        }}
                        disabled={
                          actionBusy !== null ||
                          lastActiveOwner ||
                          isSelf
                        }
                        title={
                          isSelf
                            ? 'You cannot deactivate your own account'
                            : lastActiveOwner
                              ? 'At least one active household admin is required'
                              : undefined
                        }
                        aria-label={`Deactivate ${member.email}`}
                      >
                        Deactivate
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="lnk-btn"
                        onClick={(event) => {
                          actionTriggerRef.current = event.currentTarget;
                          askAction({ kind: 'reactivate', user: member });
                        }}
                        disabled={actionBusy !== null}
                        aria-label={`Reactivate ${member.email}`}
                      >
                        Reactivate
                      </button>
                    )}
                    <button
                      type="button"
                      className="lnk-btn"
                      onClick={(event) => {
                        actionTriggerRef.current = event.currentTarget;
                        askAction({ kind: 'revoke-sessions', user: member });
                      }}
                      disabled={actionBusy !== null}
                      aria-label={`Revoke sessions for ${member.email}`}
                    >
                      Revoke sessions
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {confirm && 'user' in confirm && (
          <ConfirmPanel
            title={confirmTitleFor(confirm)}
            headingLevel={3}
            onCancel={cancelConfirm}
            busy={actionBusy !== null}
            returnFocusRef={actionTriggerRef}
          >
            <p className="panel-intro">{confirmDescriptionFor(confirm, currentUser?.id)}</p>
            {actionError && <ErrorNote message={actionError} />}
            <div className="form-actions">
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => void confirmAction()}
                disabled={actionBusy !== null}
              >
                {actionBusy !== null ? busyLabelFor(confirm) : confirmLabelFor(confirm)}
              </button>
              <button
                type="button"
                className="btn-quiet"
                onClick={cancelConfirm}
                disabled={actionBusy !== null}
              >
                Cancel
              </button>
            </div>
          </ConfirmPanel>
        )}
      </div>

      <div className="members-block" aria-labelledby="members-invites-heading">
        <h3 className="serif form-subhead" id="members-invites-heading">
          Pending invites
        </h3>
        {invitesError && !invitesLoading && (
          <ErrorBlock message={invitesError} onRetry={reloadInvites} />
        )}
        {invitesLoading && invites === null ? (
          <Loading label="Loading pending invites…" />
        ) : invites === null ? null : invites.length === 0 ? (
          <p className="muted">No pending invites.</p>
        ) : (
          <div className="ledger invites-list">
            {invites.map((invite) => (
              <div className="row member-row" key={invite.id}>
                <div className="row-main">
                  <div className="member-title-row">
                    <span className="row-title">{invite.email}</span>
                    <span className="tag">{roleLabel(invite.role)}</span>
                    <span className="tag">Pending</span>
                  </div>
                  <div className="row-meta muted">
                    Invited {formatDateTime(invite.created_at)} · Expires{' '}
                    {formatDateTime(invite.expires_at)}
                  </div>
                </div>
                <div className="member-actions">
                  <button
                    type="button"
                    className="lnk-btn"
                    onClick={(event) => {
                      actionTriggerRef.current = event.currentTarget;
                      askAction({ kind: 'revoke-invite', invite });
                    }}
                    disabled={actionBusy !== null}
                    aria-label={`Revoke invite for ${invite.email}`}
                  >
                    Revoke invite
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {confirm && confirm.kind === 'revoke-invite' && (
          <ConfirmPanel
            title={confirmTitleFor(confirm)}
            headingLevel={3}
            onCancel={cancelConfirm}
            busy={actionBusy !== null}
            returnFocusRef={actionTriggerRef}
          >
            <p className="panel-intro">{confirmDescriptionFor(confirm, currentUser?.id)}</p>
            {actionError && <ErrorNote message={actionError} />}
            <div className="form-actions">
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => void confirmAction()}
                disabled={actionBusy !== null}
              >
                {actionBusy !== null ? busyLabelFor(confirm) : confirmLabelFor(confirm)}
              </button>
              <button
                type="button"
                className="btn-quiet"
                onClick={cancelConfirm}
                disabled={actionBusy !== null}
              >
                Cancel
              </button>
            </div>
          </ConfirmPanel>
        )}
      </div>
    </section>
  );
}
