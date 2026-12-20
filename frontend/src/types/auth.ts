export type UserRole = "viewer" | "operator" | "admin";

export interface UserResponse {
  id: string;
  username: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  expires_at: string;
  user: UserResponse;
}

export interface LogoutResponse {
  revoked: boolean;
  jti: string;
}

export interface WsTicketResponse {
  ticket: string;
  expires_in: number;
  expires_at: string;
}

export interface ApiKeyResponse {
  id: string;
  user_id: string;
  name: string;
  key_prefix: string;
  role: UserRole;
  expires_at: string | null;
  revoked_at: string | null;
  last_used_at: string | null;
  created_at: string;
}

export interface ApiKeyCreatedResponse {
  api_key: ApiKeyResponse;
  secret_key: string;
}

export interface LegacySummaryResponse {
  sessions: number;
  snapshots: number;
  comparisons: number;
  incidents: number;
  watch_targets: number;
}

export interface LegacyClaimResponse {
  target_user_id: string;
  claimed_counts: LegacySummaryResponse;
}
