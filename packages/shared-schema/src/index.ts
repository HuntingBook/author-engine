export const JOB_STATUS = {
  QUEUED: 'QUEUED',
  RUNNING: 'RUNNING',
  PASSED: 'PASSED',
  FAILED: 'FAILED',
  NEEDS_REVIEW: 'NEEDS_REVIEW',
  CANCELED: 'CANCELED'
} as const;

export type JobStatus = (typeof JOB_STATUS)[keyof typeof JOB_STATUS];

export type QualityGateResult = {
  passed: boolean;
  score: number;
  issues: string[];
  needsReview: boolean;
};

export type CostBreakdown = {
  tokenIn: number;
  tokenOut: number;
  estimatedUsd: number;
  modelProfile: string;
};

export type JobSummary = {
  id: string;
  type:
  | 'GENERATE_LECTURE'
  | 'GENERATE_BATCH'
  | 'EXPORT'
  | 'ASSIST_EDIT'
  | 'WORKFLOW_UPDATE';
  status: JobStatus;
  lectureId?: string;
  courseId?: string;
  message?: string;
  createdAt: string;
  updatedAt: string;
};

export type LectureContentResponse = {
  lectureId: string;
  status: JobStatus;
  fromCache: boolean;
  markdown: string | null;
  quality: QualityGateResult | null;
  cost: CostBreakdown | null;
};

// ── Phase A: Studio + SSE types ──

export type SystemOverview = {
  running: number;
  failed: number;
  cacheHitRate: number;
  todayCostUsd: number;
};

export type SystemStreamEvent = {
  type: 'task' | 'cost' | 'cache' | 'error' | 'token' | 'log' | 'heartbeat';
  payload: Record<string, unknown>;
  timestamp: string;
};

// ── Phase B: DAG types (placeholder) ──

export type RunDagNode = {
  id: string;
  label: string;
  status: JobStatus;
  durationMs?: number;
  tokenIn?: number;
  tokenOut?: number;
  costUsd?: number;
  failCount?: number;
  lastError?: string;
};

export type RunDagEdge = {
  source: string;
  target: string;
};

export type RunLogEvent = {
  timestamp: string;
  nodeId: string;
  level: 'info' | 'warn' | 'error';
  message: string;
};

export type WorkflowConfig = {
  id: string;
  name: string;
  dagJson: {
    nodes: RunDagNode[];
    edges: RunDagEdge[];
  };
  isDefault: boolean;
  createdAt: string;
  updatedAt: string;
};

// ── Phase C: Reader + Assist types (placeholder) ──

export type AssistActionRequest = {
  action:
  | 'rewrite'
  | 'expand'
  | 'explain'
  | 'summarize'
  | 'improve_clarity'
  | 'add_example';
  selectedText: string;
  context?: string;
};

export type LectureVersion = {
  id: string;
  lectureId: string;
  versionNo: number;
  content: string;
  createdAt: string;
};

export type DiffChunk = {
  type: 'add' | 'remove' | 'unchanged';
  content: string;
  lineStart: number;
  lineEnd: number;
};

// ── Phase D: Observability types (placeholder) ──

export type CostSeries = {
  date: string;
  costUsd: number;
  courseId?: string;
  agentName?: string;
};

export type TokenSeries = {
  date: string;
  promptTokens: number;
  completionTokens: number;
  avgPerLecture: number;
};

export type CacheSeries = {
  date: string;
  hitRatio: number;
  totalHits: number;
  totalMisses: number;
};

export type LatencySeries = {
  date: string;
  avgMs: number;
  p95Ms: number;
  sampleCount: number;
};

export type LlmAdaptiveRole = {
  role: 'writer' | 'reviewer' | 'struct' | 'parser' | 'formatter' | string;
  provider: string;
  model: string;
  baseLimit: number;
  adaptiveLimit: number;
  effectiveLimit: number;
  inUse: number;
  utilization: number;
  circuitOpen: boolean;
  retryAfterSeconds: number;
  consecutiveFailures: number;
};

export type LlmAdaptiveSnapshot = {
  adaptiveEnabled: boolean;
  roles: LlmAdaptiveRole[];
  updatedAt: string;
};

// ── Phase E: RBAC types (placeholder) ──

export type TenantSession = {
  tenantId: string;
  userId: string;
  role: 'owner' | 'admin' | 'editor' | 'viewer';
  sessionToken: string;
};

export type RolePermission = {
  role: string;
  resource: string;
  actions: string[];
};

// ── Auth / RBAC / Billing / Entitlement contracts ──

export type AuthSession = {
  authenticated: boolean;
  tenantId: string | null;
  tenantName: string | null;
  role: 'owner' | 'admin' | 'editor' | 'viewer' | string | null;
  userId: string | null;
  displayName: string | null;
  email?: string | null;
  permissions: Record<string, string[]>;
  expiresAt: string | null;
};

export type RegisterRequest = {
  email: string;
  password: string;
  displayName: string;
  useBearer?: boolean;
};

export type LoginRequest = {
  email: string;
  password: string;
  useBearer?: boolean;
};

export type RefreshRequest = {
  refreshToken?: string;
  useBearer?: boolean;
};

export type RolePermissionMap = Record<string, string[]>;

export type TenantMember = {
  membershipId: string;
  userId: string;
  email: string | null;
  displayName: string | null;
  role: string;
  isDefault: boolean;
  joinedAt: string;
};

export type BillingPlan = {
  id: string;
  code: string;
  name: string;
  priceMonthly: number;
  currency: string;
  monthlyReadQuota: number;
  monthlyGenerateQuota: number;
  features?: Record<string, unknown>;
};

export type Subscription = {
  id: string;
  provider: 'stripe' | 'alipay' | 'wechat' | string;
  status: 'PENDING' | 'ACTIVE' | 'PAST_DUE' | 'CANCELED' | string;
  planId: string | null;
  currentPeriodStart: string | null;
  currentPeriodEnd: string | null;
};

export type Transaction = {
  id: string;
  provider: 'stripe' | 'alipay' | 'wechat' | string;
  status: 'PENDING' | 'ACTIVE' | 'PAST_DUE' | 'CANCELED' | string;
  amount: number;
  currency: string;
  externalTransactionId: string;
  createdAt: string;
  updatedAt: string;
};

export type EntitlementSnapshot = {
  planCode: string;
  status: string;
  monthlyReadQuota: number;
  monthlyGenerateQuota: number;
  usedRead: number;
  usedGenerate: number;
  allowedCourses: string[];
};

export type PermissionDeniedPayload = {
  permissionDeniedReason: string;
  entitlementSnapshot?: EntitlementSnapshot;
};
