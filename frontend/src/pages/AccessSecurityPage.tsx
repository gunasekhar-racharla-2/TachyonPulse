import {
  AlertCircle,
  Check,
  Copy,
  Database,
  KeyRound,
  Plus,
  RefreshCw,
  Shield,
  Trash2,
  UserCheck,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthContext";
import {
  ApiError,
  claimLegacyRecords,
  createApiKey,
  createUser,
  fetchLegacySummary,
  listApiKeys,
  listUsers,
  revokeApiKey,
  updateUserStatus,
} from "../services/apiClient";
import type {
  ApiKeyCreatedResponse,
  ApiKeyResponse,
  LegacyClaimResponse,
  LegacySummaryResponse,
  UserResponse,
  UserRole,
} from "../types/auth";
import { formatDateTime } from "../utils/formatters";

const ROLE_ORDER: Record<UserRole, number> = {
  viewer: 1,
  operator: 2,
  admin: 3,
};

function computeApiKeyStatus(key: ApiKeyResponse): "active" | "revoked" | "expired" {
  if (key.revoked_at) {
    return "revoked";
  }
  if (key.expires_at && Date.parse(key.expires_at) <= Date.now()) {
    return "expired";
  }
  return "active";
}

export function AccessSecurityPage() {
  const { user, isAdmin } = useAuth();
  const callerRole: UserRole = user?.role ?? "viewer";

  const [apiKeys, setApiKeys] = useState<ApiKeyResponse[]>([]);
  const [keysLoading, setKeysLoading] = useState(true);
  const [keysError, setKeysError] = useState<string | null>(null);
  const [includeAllKeys, setIncludeAllKeys] = useState(false);

  const [newKeyName, setNewKeyName] = useState("");
  const [newKeyRole, setNewKeyRole] = useState<UserRole>(callerRole);
  const [newKeyExpiresDays, setNewKeyExpiresDays] = useState<string>("90");
  const [creatingKey, setCreatingKey] = useState(false);
  const [createdSecret, setCreatedSecret] = useState<ApiKeyCreatedResponse | null>(null);
  const [copiedSecret, setCopiedSecret] = useState(false);
  const [confirmRevokeKeyId, setConfirmRevokeKeyId] = useState<string | null>(null);

  // Admin-only Users & Legacy State
  const [users, setUsers] = useState<UserResponse[]>([]);
  const [legacySummary, setLegacySummary] = useState<LegacySummaryResponse | null>(null);
  const [adminLoading, setAdminLoading] = useState(false);
  const [adminError, setAdminError] = useState<string | null>(null);
  const [adminMessage, setAdminMessage] = useState<string | null>(null);

  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newUserRole, setNewUserRole] = useState<UserRole>("operator");
  const [creatingUser, setCreatingUser] = useState(false);
  const [confirmToggleUserId, setConfirmToggleUserId] = useState<string | null>(null);

  const [claimUserId, setClaimUserId] = useState("");
  const [confirmClaim, setConfirmClaim] = useState(false);
  const [claimingLegacy, setClaimingLegacy] = useState(false);
  const [lastClaimResult, setLastClaimResult] = useState<LegacyClaimResponse | null>(null);

  useEffect(() => {
    setNewKeyRole(callerRole);
  }, [callerRole]);

  const loadApiKeys = useCallback(async () => {
    setKeysLoading(true);
    setKeysError(null);
    try {
      const list = await listApiKeys(isAdmin && includeAllKeys);
      setApiKeys(list);
    } catch (err) {
      setKeysError(err instanceof ApiError ? err.message : "Failed to load API keys.");
    } finally {
      setKeysLoading(false);
    }
  }, [includeAllKeys, isAdmin]);

  const loadAdminData = useCallback(async () => {
    if (!isAdmin) return;
    setAdminLoading(true);
    setAdminError(null);
    try {
      const [userList, legSum] = await Promise.all([listUsers(100), fetchLegacySummary()]);
      setUsers(userList);
      setLegacySummary(legSum);
      if (userList.length > 0 && !claimUserId) {
        const firstActive = userList.find((u) => u.is_active) ?? userList[0];
        setClaimUserId(firstActive.id);
      }
    } catch (err) {
      setAdminError(
        err instanceof ApiError ? err.message : "Failed to load administrator security panels.",
      );
    } finally {
      setAdminLoading(false);
    }
  }, [claimUserId, isAdmin]);

  useEffect(() => {
    void loadApiKeys();
  }, [loadApiKeys]);

  useEffect(() => {
    void loadAdminData();
  }, [loadAdminData]);

  const allowedKeyRoles = (["viewer", "operator", "admin"] as UserRole[]).filter(
    (r) => ROLE_ORDER[r] <= ROLE_ORDER[callerRole],
  );

  const handleCreateApiKey = async (e: FormEvent) => {
    e.preventDefault();
    const clean = newKeyName.trim();
    if (!clean) {
      setKeysError("API key name cannot be blank.");
      return;
    }
    const parsedDays = newKeyExpiresDays.trim() ? Number(newKeyExpiresDays) : null;
    if (
      parsedDays !== null &&
      (!Number.isInteger(parsedDays) || parsedDays < 1 || parsedDays > 3650)
    ) {
      setKeysError("Expiration must be between 1 and 3650 days (or blank for none).");
      return;
    }

    setCreatingKey(true);
    setKeysError(null);
    setCreatedSecret(null);
    setCopiedSecret(false);
    try {
      const created = await createApiKey({
        name: clean,
        role: newKeyRole,
        expires_in_days: parsedDays,
      });
      setCreatedSecret(created);
      setNewKeyName("");
      await loadApiKeys();
    } catch (err) {
      setKeysError(err instanceof ApiError ? err.message : "Failed to create API key.");
    } finally {
      setCreatingKey(false);
    }
  };

  const handleCopySecret = async () => {
    if (!createdSecret) return;
    try {
      await navigator.clipboard.writeText(createdSecret.secret_key);
      setCopiedSecret(true);
    } catch {
      setKeysError("Clipboard copy failed. Select and copy the key manually before dismissing.");
    }
  };

  const handleRevokeKey = async (key: ApiKeyResponse) => {
    setKeysError(null);
    try {
      const useOverride = isAdmin && user !== null && key.user_id !== user.id;
      await revokeApiKey(key.id, useOverride);
      setConfirmRevokeKeyId(null);
      await loadApiKeys();
    } catch (err) {
      setKeysError(err instanceof ApiError ? err.message : "Failed to revoke API key.");
    }
  };

  const handleCreateUser = async (e: FormEvent) => {
    e.preventDefault();
    setAdminError(null);
    setAdminMessage(null);
    const clean = newUsername.trim();
    if (clean.length < 3 || newPassword.length < 8) {
      setAdminError("Username must be at least 3 characters and password at least 8 characters.");
      return;
    }
    setCreatingUser(true);
    try {
      const created = await createUser({
        username: clean,
        password: newPassword,
        role: newUserRole,
      });
      setNewUsername("");
      setNewPassword("");
      setAdminMessage(`Provisioned user '${created.username}' with role '${created.role}'.`);
      await loadAdminData();
    } catch (err) {
      setAdminError(err instanceof ApiError ? err.message : "Failed to provision user.");
    } finally {
      setCreatingUser(false);
    }
  };

  const handleToggleUserActive = async (target: UserResponse) => {
    setAdminError(null);
    setAdminMessage(null);
    try {
      const updated = await updateUserStatus(target.id, { is_active: !target.is_active });
      setConfirmToggleUserId(null);
      setAdminMessage(
        `${updated.username} is now ${updated.is_active ? "active" : "disabled"}.`,
      );
      await loadAdminData();
    } catch (err) {
      setAdminError(err instanceof ApiError ? err.message : "Failed to update user account.");
    }
  };

  const handleClaimLegacy = async () => {
    if (!claimUserId) return;
    setClaimingLegacy(true);
    setAdminError(null);
    setAdminMessage(null);
    try {
      const result = await claimLegacyRecords(claimUserId);
      setLastClaimResult(result);
      setConfirmClaim(false);
      setAdminMessage("Legacy unowned records assigned and audit-logged.");
      await loadAdminData();
    } catch (err) {
      setAdminError(err instanceof ApiError ? err.message : "Failed to claim legacy records.");
    } finally {
      setClaimingLegacy(false);
    }
  };

  const legacyTotal = legacySummary
    ? legacySummary.sessions +
      legacySummary.snapshots +
      legacySummary.comparisons +
      legacySummary.incidents +
      legacySummary.watch_targets
    : 0;

  return (
    <main className="mx-auto max-w-[1600px] space-y-6 px-4 py-6 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-semibold text-slate-100">
            <KeyRound className="h-5 w-5 text-cyan-400" />
            Access & API Key Security
          </h1>
          <p className="mt-0.5 text-xs text-slate-400">
            Manage scoped programmatic API keys without exposing secret hashes
            {isAdmin ? ", plus administrator user and legacy record controls." : "."}
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            void loadApiKeys();
            if (isAdmin) void loadAdminData();
          }}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          Refresh
        </button>
      </div>

      {/* Section 1: Scoped API Key Management (All Authenticated Users) */}
      <section className="space-y-4 rounded-xl border border-slate-800/90 bg-slate-900/75 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">API Keys</h2>
            <p className="text-xs text-slate-400">
              API key secrets are shown once at creation and stored as SHA-256 hashes on the server.
            </p>
          </div>
          {isAdmin && (
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={includeAllKeys}
                onChange={(e) => setIncludeAllKeys(e.target.checked)}
                className="rounded border-slate-700 bg-slate-950"
              />
              Show all team API keys (Admin view)
            </label>
          )}
        </div>

        {keysError && (
          <div
            role="alert"
            className="flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200"
          >
            <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
            <span>{keysError}</span>
          </div>
        )}

        {createdSecret && (
          <div
            role="region"
            aria-label="Generated API Key Secret"
            className="space-y-2 rounded-xl border border-amber-500/50 bg-amber-950/30 p-4 text-xs text-amber-100"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <strong className="text-amber-300">
                Save your API key now — it cannot be retrieved after dismissing!
              </strong>
              <button
                type="button"
                onClick={() => {
                  setCreatedSecret(null);
                  setCopiedSecret(false);
                }}
                className="rounded border border-amber-500/40 px-2 py-0.5 text-[11px] text-amber-200 hover:bg-amber-500/20"
              >
                Dismiss Secret
              </button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <code
                data-testid="one-time-api-key-secret"
                className="flex-1 break-all rounded border border-amber-500/30 bg-slate-950 px-3 py-2 font-mono text-xs text-emerald-300"
              >
                {createdSecret.secret_key}
              </code>
              <button
                type="button"
                onClick={() => void handleCopySecret()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/20 px-3 py-2 text-xs font-medium text-emerald-200 hover:bg-emerald-500/30"
              >
                {copiedSecret ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copiedSecret ? "Copied" : "Copy Key"}
              </button>
            </div>
          </div>
        )}

        <form
          onSubmit={(e) => void handleCreateApiKey(e)}
          className="grid grid-cols-1 gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:grid-cols-12"
        >
          <div className="sm:col-span-5">
            <label htmlFor="api-key-name" className="mb-1 block text-[11px] text-slate-400">
              Key Name
            </label>
            <input
              id="api-key-name"
              type="text"
              value={newKeyName}
              disabled={creatingKey}
              onChange={(e) => setNewKeyName(e.target.value)}
              placeholder="ci-benchmark-runner"
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-500/50 focus:outline-none"
            />
          </div>
          <div className="sm:col-span-3">
            <label htmlFor="api-key-role" className="mb-1 block text-[11px] text-slate-400">
              Role Scope
            </label>
            <select
              id="api-key-role"
              value={newKeyRole}
              disabled={creatingKey}
              onChange={(e) => setNewKeyRole(e.target.value as UserRole)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 focus:border-cyan-500/50 focus:outline-none"
            >
              {allowedKeyRoles.map((roleOpt) => (
                <option key={roleOpt} value={roleOpt}>
                  {roleOpt}
                </option>
              ))}
            </select>
          </div>
          <div className="sm:col-span-2">
            <label htmlFor="api-key-expires" className="mb-1 block text-[11px] text-slate-400">
              Expires (Days)
            </label>
            <input
              id="api-key-expires"
              type="number"
              min={1}
              max={3650}
              value={newKeyExpiresDays}
              disabled={creatingKey}
              onChange={(e) => setNewKeyExpiresDays(e.target.value)}
              placeholder="90"
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 focus:border-cyan-500/50 focus:outline-none"
            />
          </div>
          <div className="flex items-end sm:col-span-2">
            <button
              type="submit"
              disabled={creatingKey}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              {creatingKey ? "Creating..." : "Create API Key"}
            </button>
          </div>
        </form>

        {keysLoading ? (
          <p className="py-4 text-center text-xs text-slate-400">Loading API keys...</p>
        ) : apiKeys.length === 0 ? (
          <p className="rounded-lg border border-dashed border-slate-800 py-6 text-center text-xs text-slate-500">
            No API keys issued yet. Create a scoped key above for CLI or CI integrations.
          </p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/60">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="px-3 py-2">Name</th>
                  <th className="px-3 py-2">Prefix</th>
                  <th className="px-3 py-2">Role</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Created</th>
                  <th className="px-3 py-2">Last Used</th>
                  <th className="px-3 py-2">Expires</th>
                  <th className="px-3 py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {apiKeys.map((key) => {
                  const keyStatus = computeApiKeyStatus(key);
                  const badgeClass =
                    keyStatus === "active"
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                      : keyStatus === "expired"
                        ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
                        : "border-rose-500/40 bg-rose-500/15 text-rose-300";
                  return (
                    <tr key={key.id} className="hover:bg-slate-900/60">
                      <td className="px-3 py-2 font-medium text-slate-100">{key.name}</td>
                      <td className="px-3 py-2 font-mono text-slate-300">{key.key_prefix}…</td>
                      <td className="px-3 py-2 font-mono text-slate-300">{key.role}</td>
                      <td className="px-3 py-2">
                        <span
                          className={`inline-block rounded-full border px-2 py-0.5 font-mono text-[10px] ${badgeClass}`}
                        >
                          {keyStatus}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-slate-400">{formatDateTime(key.created_at)}</td>
                      <td className="px-3 py-2 text-slate-400">
                        {key.last_used_at ? formatDateTime(key.last_used_at) : "Never"}
                      </td>
                      <td className="px-3 py-2 text-slate-400">
                        {key.expires_at ? formatDateTime(key.expires_at) : "Never"}
                      </td>
                      <td className="px-3 py-2 text-right">
                        {keyStatus !== "revoked" &&
                          (confirmRevokeKeyId === key.id ? (
                            <span className="inline-flex items-center gap-1">
                              <button
                                type="button"
                                onClick={() => void handleRevokeKey(key)}
                                className="rounded border border-rose-500/50 bg-rose-500/20 px-2 py-0.5 text-[11px] font-medium text-rose-200 hover:bg-rose-500/30"
                              >
                                Confirm Revoke
                              </button>
                              <button
                                type="button"
                                onClick={() => setConfirmRevokeKeyId(null)}
                                className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300"
                              >
                                Cancel
                              </button>
                            </span>
                          ) : (
                            <button
                              type="button"
                              onClick={() => setConfirmRevokeKeyId(key.id)}
                              className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[11px] text-rose-300 hover:border-rose-500/40"
                            >
                              <Trash2 className="h-3 w-3" />
                              Revoke
                            </button>
                          ))}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Section 2: Admin User Management & Legacy Claim */}
      {isAdmin && (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
          <section className="space-y-4 rounded-xl border border-slate-800/90 bg-slate-900/75 p-4 xl:col-span-7">
            <div className="flex items-center gap-2">
              <Users className="h-4 w-4 text-cyan-400" />
              <h2 className="text-sm font-semibold text-slate-100">
                User Account Management (Admin)
              </h2>
            </div>

            {adminError && (
              <div
                role="alert"
                className="flex items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200"
              >
                <AlertCircle className="h-4 w-4 shrink-0 text-rose-400" />
                <span>{adminError}</span>
              </div>
            )}
            {adminMessage && (
              <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200">
                {adminMessage}
              </div>
            )}

            <form
              onSubmit={(e) => void handleCreateUser(e)}
              className="grid grid-cols-1 gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:grid-cols-12"
            >
              <input
                aria-label="New team username"
                type="text"
                value={newUsername}
                disabled={creatingUser}
                onChange={(e) => setNewUsername(e.target.value)}
                placeholder="Username (min 3)"
                className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 sm:col-span-4"
              />
              <input
                aria-label="New team password"
                type="password"
                value={newPassword}
                disabled={creatingUser}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Password (min 8)"
                className="rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 sm:col-span-4"
              />
              <select
                aria-label="New team user role"
                value={newUserRole}
                disabled={creatingUser}
                onChange={(e) => setNewUserRole(e.target.value as UserRole)}
                className="rounded border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100 sm:col-span-2"
              >
                <option value="viewer">viewer</option>
                <option value="operator">operator</option>
                <option value="admin">admin</option>
              </select>
              <button
                type="submit"
                disabled={creatingUser}
                className="rounded bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50 sm:col-span-2"
              >
                {creatingUser ? "Adding..." : "Add User"}
              </button>
            </form>

            {adminLoading ? (
              <p className="py-4 text-center text-xs text-slate-400">Loading users...</p>
            ) : (
              <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-950/60">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="px-3 py-2">Username</th>
                      <th className="px-3 py-2">Role</th>
                      <th className="px-3 py-2">Status</th>
                      <th className="px-3 py-2 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80">
                    {users.map((u) => (
                      <tr key={u.id}>
                        <td className="px-3 py-2 font-medium text-slate-100">
                          {u.username}
                          {user?.id === u.id && (
                            <span className="ml-1.5 text-[10px] text-cyan-400">(you)</span>
                          )}
                        </td>
                        <td className="px-3 py-2 font-mono text-slate-300">{u.role}</td>
                        <td className="px-3 py-2">
                          <span
                            className={`rounded-full border px-2 py-0.5 font-mono text-[10px] ${
                              u.is_active
                                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                                : "border-rose-500/40 bg-rose-500/15 text-rose-300"
                            }`}
                          >
                            {u.is_active ? "active" : "disabled"}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right">
                          {user?.id !== u.id &&
                            (confirmToggleUserId === u.id ? (
                              <span className="inline-flex gap-1">
                                <button
                                  type="button"
                                  onClick={() => void handleToggleUserActive(u)}
                                  className="rounded border border-amber-500/40 bg-amber-500/20 px-2 py-0.5 text-[11px] text-amber-200"
                                >
                                  Confirm
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setConfirmToggleUserId(null)}
                                  className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300"
                                >
                                  Cancel
                                </button>
                              </span>
                            ) : (
                              <button
                                type="button"
                                onClick={() => setConfirmToggleUserId(u.id)}
                                className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-[11px] text-slate-200 hover:bg-slate-700"
                              >
                                {u.is_active ? "Disable" : "Activate"}
                              </button>
                            ))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="space-y-4 rounded-xl border border-slate-800/90 bg-slate-900/75 p-4 xl:col-span-5">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-amber-400" />
              <h2 className="text-sm font-semibold text-slate-100">
                Legacy Historical Records (Admin)
              </h2>
            </div>
            <p className="text-xs text-slate-400">
              Pre-authentication records remain quarantined under{" "}
              <code className="text-slate-200">legacy_unowned</code> until an administrator
              explicitly assigns ownership.
            </p>

            {legacySummary && (
              <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-3">
                {(
                  [
                    ["Sessions", legacySummary.sessions],
                    ["Snapshots", legacySummary.snapshots],
                    ["Comparisons", legacySummary.comparisons],
                    ["Incidents", legacySummary.incidents],
                    ["Watch Targets", legacySummary.watch_targets],
                  ] as const
                ).map(([label, cnt]) => (
                  <div
                    key={label}
                    className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5"
                  >
                    <div className="text-[11px] text-slate-400">{label}</div>
                    <div className="mt-0.5 font-mono text-sm font-semibold text-slate-100">
                      {cnt}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {legacyTotal > 0 ? (
              <div className="space-y-3 rounded-lg border border-amber-500/30 bg-amber-950/20 p-3 text-xs">
                <div>
                  <label htmlFor="legacy-claim-user" className="mb-1 block text-slate-300">
                    Assign {legacyTotal} unowned records to user:
                  </label>
                  <select
                    id="legacy-claim-user"
                    value={claimUserId}
                    onChange={(e) => setClaimUserId(e.target.value)}
                    className="w-full rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                  >
                    {users.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.username} ({u.role})
                      </option>
                    ))}
                  </select>
                </div>

                {confirmClaim ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={claimingLegacy}
                      onClick={() => void handleClaimLegacy()}
                      className="inline-flex items-center gap-1.5 rounded bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500"
                    >
                      <UserCheck className="h-3.5 w-3.5" />
                      {claimingLegacy ? "Claiming..." : "Confirm Audit Claim"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmClaim(false)}
                      className="rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
                    >
                      Cancel
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => setConfirmClaim(true)}
                    className="inline-flex items-center gap-1.5 rounded border border-amber-500/40 bg-amber-500/20 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/30"
                  >
                    <Shield className="h-3.5 w-3.5" />
                    Claim Legacy Ownership...
                  </button>
                )}
              </div>
            ) : (
              <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs text-slate-400">
                No unowned historical records remain.
              </div>
            )}

            {lastClaimResult && (
              <div className="rounded border border-emerald-500/30 bg-emerald-950/20 px-3 py-2 font-mono text-[11px] text-emerald-200">
                Claimed S:{lastClaimResult.claimed_counts.sessions} · Sn:
                {lastClaimResult.claimed_counts.snapshots} · C:
                {lastClaimResult.claimed_counts.comparisons} · I:
                {lastClaimResult.claimed_counts.incidents}
              </div>
            )}
          </section>
        </div>
      )}
    </main>
  );
}
