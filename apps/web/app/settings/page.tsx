'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useToast } from '@/components/toast-provider';
import { useAuth } from '@/lib/auth';

type TenantMember = {
  membershipId: string;
  userId: string;
  email: string;
  displayName: string;
  role: string;
  isDefault: boolean;
  joinedAt: string;
};

type RoleRow = {
  id: string;
  name: string;
  permissions: Array<{ resource: string; actions: string[] }>;
};

type BillingPlan = {
  id: string;
  code: string;
  name: string;
  priceMonthly: number;
  currency: string;
  monthlyReadQuota: number;
  monthlyGenerateQuota: number;
};

type Subscription = {
  id: string;
  provider: string;
  status: string;
  planId: string | null;
  currentPeriodStart: string | null;
  currentPeriodEnd: string | null;
};

type EntitlementPayload = {
  planCode: string;
  status: string;
  monthlyReadQuota: number;
  monthlyGenerateQuota: number;
  usedRead: number;
  usedGenerate: number;
  allowedCourses: string[];
};

async function readJson<T>(url: string): Promise<T | null> {
  try {
    const res = await fetch(url, { cache: 'no-store' });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}

export default function SettingsPage() {
  const { pushToast } = useToast();
  const { user, hasPermission } = useAuth();
  const [loading, setLoading] = useState(true);
  const [members, setMembers] = useState<TenantMember[]>([]);
  const [roles, setRoles] = useState<RoleRow[]>([]);
  const [plans, setPlans] = useState<BillingPlan[]>([]);
  const [subscription, setSubscription] = useState<Subscription | null>(null);
  const [entitlement, setEntitlement] = useState<EntitlementPayload | null>(null);

  const [memberEmail, setMemberEmail] = useState('');
  const [memberName, setMemberName] = useState('');
  const [memberRole, setMemberRole] = useState('viewer');

  const [newRoleName, setNewRoleName] = useState('');
  const [scopeInput, setScopeInput] = useState('');
  const [checkoutProvider, setCheckoutProvider] = useState('stripe');

  const canManageMembers = hasPermission('users', 'write') || hasPermission('users', 'invite');
  const canManageRoles = hasPermission('settings', 'admin');
  const canManageBilling = hasPermission('billing', 'write');
  const canUpdateScopes = hasPermission('settings', 'write');

  const refreshData = useCallback(async () => {
    setLoading(true);
    const [membersRes, rolesRes, plansRes, subRes, entRes] = await Promise.all([
      readJson<{ members: TenantMember[] }>('/api/tenants/current/members'),
      readJson<{ roles: RoleRow[] }>('/api/tenants/current/roles'),
      readJson<{ plans: BillingPlan[] }>('/api/billing/plans'),
      readJson<{ subscription: Subscription | null }>('/api/billing/subscription'),
      readJson<{ entitlement: EntitlementPayload }>('/api/entitlements/current')
    ]);
    setMembers(membersRes?.members || []);
    setRoles(rolesRes?.roles || []);
    setPlans(plansRes?.plans || []);
    setSubscription(subRes?.subscription || null);
    setEntitlement(entRes?.entitlement || null);
    setScopeInput((entRes?.entitlement?.allowedCourses || []).join(','));
    setLoading(false);
  }, []);

  useEffect(() => {
    void refreshData();
  }, [refreshData]);

  const roleOptions = useMemo(() => ['owner', 'admin', 'editor', 'viewer'], []);

  async function addMember() {
    if (!memberEmail.trim()) return;
    const res = await fetch('/api/tenants/current/members', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email: memberEmail, displayName: memberName, role: memberRole })
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) {
      pushToast({ tone: 'error', title: '添加成员失败', description: payload?.error || '请求失败' });
      return;
    }
    pushToast({ tone: 'success', title: '成员已更新' });
    setMemberEmail('');
    setMemberName('');
    setMemberRole('viewer');
    void refreshData();
  }

  async function updateMemberRole(memberId: string, role: string) {
    const res = await fetch(`/api/tenants/current/members/${memberId}/role`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ role })
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) {
      pushToast({ tone: 'error', title: '角色更新失败', description: payload?.error || '请求失败' });
      return;
    }
    pushToast({ tone: 'success', title: '成员角色已更新' });
    void refreshData();
  }

  async function removeMember(memberId: string) {
    const res = await fetch(`/api/tenants/current/members/${memberId}`, { method: 'DELETE' });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) {
      pushToast({ tone: 'error', title: '移除成员失败', description: payload?.error || '请求失败' });
      return;
    }
    pushToast({ tone: 'success', title: '成员已移除' });
    void refreshData();
  }

  async function createRole() {
    if (!newRoleName.trim()) return;
    const res = await fetch('/api/tenants/current/roles', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: newRoleName.trim(),
        permissions: [{ resource: 'library', actions: ['read'] }]
      })
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) {
      pushToast({ tone: 'error', title: '创建角色失败', description: payload?.error || '请求失败' });
      return;
    }
    pushToast({ tone: 'success', title: '角色已创建' });
    setNewRoleName('');
    void refreshData();
  }

  async function checkout(planCode: string) {
    const res = await fetch('/api/billing/checkout', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ provider: checkoutProvider, planCode })
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) {
      pushToast({ tone: 'error', title: '下单失败', description: payload?.error || '请求失败' });
      return;
    }
    const url = payload?.checkoutUrl;
    if (url) {
      window.open(String(url), '_blank', 'noopener,noreferrer');
    }
    pushToast({ tone: 'info', title: '支付任务已创建', description: payload?.transactionId || '' });
  }

  async function saveScopes() {
    const courseIds = scopeInput
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
    const res = await fetch('/api/entitlements/current/course-scopes', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ courseIds })
    });
    const payload = await res.json().catch(() => ({}));
    if (!res.ok) {
      pushToast({ tone: 'error', title: '保存范围失败', description: payload?.error || '请求失败' });
      return;
    }
    pushToast({ tone: 'success', title: '课程授权范围已保存' });
    void refreshData();
  }

  if (loading) {
    return <section className="surface settings-grid">加载中...</section>;
  }

  return (
    <section className="settings-grid">
      <article className="settings-card">
        <h2>当前会话</h2>
        <p>用户：{user?.displayName || '-'}</p>
        <p>角色：{user?.role || '-'}</p>
        <p>租户：{user?.tenantName || '-'}</p>
      </article>

      <article className="settings-card">
        <h2>成员管理</h2>
        {canManageMembers ? (
          <div style={{ display: 'grid', gap: 8, marginBottom: 12 }}>
            <input
              value={memberEmail}
              onChange={(e) => setMemberEmail(e.target.value)}
              placeholder="成员邮箱"
              style={{ padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 8 }}
            />
            <input
              value={memberName}
              onChange={(e) => setMemberName(e.target.value)}
              placeholder="成员昵称（可选）"
              style={{ padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 8 }}
            />
            <select
              value={memberRole}
              onChange={(e) => setMemberRole(e.target.value)}
              style={{ padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 8 }}
            >
              {roleOptions.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
            <button onClick={addMember} style={{ padding: '8px 10px' }}>
              添加/更新成员
            </button>
          </div>
        ) : (
          <p>无成员管理权限</p>
        )}
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', minWidth: 560 }}>
            <thead>
              <tr>
                <th>成员</th>
                <th>邮箱</th>
                <th>角色</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {members.map((member) => (
                <tr key={member.membershipId}>
                  <td>{member.displayName || '-'}</td>
                  <td>{member.email}</td>
                  <td>
                    {canManageMembers ? (
                      <select
                        value={member.role}
                        onChange={(e) => {
                          void updateMemberRole(member.membershipId, e.target.value);
                        }}
                      >
                        {roleOptions.map((item) => (
                          <option key={item} value={item}>
                            {item}
                          </option>
                        ))}
                      </select>
                    ) : (
                      member.role
                    )}
                  </td>
                  <td>
                    {canManageMembers ? (
                      <button onClick={() => void removeMember(member.membershipId)}>移除</button>
                    ) : (
                      '-'
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </article>

      <article className="settings-card">
        <h2>角色权限</h2>
        {canManageRoles ? (
          <div style={{ display: 'grid', gap: 8, marginBottom: 12 }}>
            <input
              value={newRoleName}
              onChange={(e) => setNewRoleName(e.target.value)}
              placeholder="新角色名称"
              style={{ padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 8 }}
            />
            <button onClick={createRole} style={{ padding: '8px 10px' }}>
              创建角色
            </button>
          </div>
        ) : null}
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {roles.map((role) => (
            <li key={role.id} style={{ marginBottom: 6 }}>
              <strong>{role.name}</strong>：{role.permissions.map((p) => `${p.resource}(${p.actions.join(',')})`).join('；')}
            </li>
          ))}
        </ul>
      </article>

      <article className="settings-card">
        <h2>订阅与计费</h2>
        <p>当前订阅：{subscription ? `${subscription.provider} / ${subscription.status}` : '未订阅'}</p>
        <p>套餐：{entitlement?.planCode || '-'}</p>
        <p>
          配额：阅读 {entitlement?.usedRead || 0}/{entitlement?.monthlyReadQuota || 0}，生成{' '}
          {entitlement?.usedGenerate || 0}/{entitlement?.monthlyGenerateQuota || 0}
        </p>
        <div style={{ display: 'grid', gap: 8, marginBottom: 12 }}>
          <select
            value={checkoutProvider}
            onChange={(e) => setCheckoutProvider(e.target.value)}
            disabled={!canManageBilling}
            style={{ padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 8 }}
          >
            <option value="stripe">Stripe</option>
            <option value="alipay">支付宝</option>
            <option value="wechat">微信支付</option>
          </select>
        </div>
        <div style={{ display: 'grid', gap: 8 }}>
          {plans.map((plan) => (
            <div key={plan.id} style={{ border: '1px solid var(--line)', borderRadius: 10, padding: 10 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                <strong>{plan.name}</strong>
                <span>
                  {plan.priceMonthly} {plan.currency}/月
                </span>
              </div>
              <p style={{ margin: '6px 0' }}>
                阅读配额 {plan.monthlyReadQuota} · 生成配额 {plan.monthlyGenerateQuota}
              </p>
              <button disabled={!canManageBilling} onClick={() => void checkout(plan.code)}>
                购买/升级
              </button>
            </div>
          ))}
        </div>
      </article>

      <article className="settings-card">
        <h2>课程授权范围</h2>
        <p>填写课程 ID（逗号分隔），为空表示不限制课程范围。</p>
        <textarea
          value={scopeInput}
          onChange={(e) => setScopeInput(e.target.value)}
          rows={4}
          style={{ width: '100%', padding: '8px 10px', border: '1px solid var(--line)', borderRadius: 8 }}
          disabled={!canUpdateScopes}
        />
        <button disabled={!canUpdateScopes} onClick={() => void saveScopes()} style={{ marginTop: 8 }}>
          保存范围
        </button>
      </article>
    </section>
  );
}
