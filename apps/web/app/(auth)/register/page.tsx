'use client';

import Link from 'next/link';
import { FormEvent, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth } from '@/lib/auth';

export default function RegisterPage() {
    const router = useRouter();
    const { register, authenticated, loading } = useAuth();
    const [displayName, setDisplayName] = useState('');
    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [pending, setPending] = useState(false);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        if (!loading && authenticated) {
            router.replace('/studio');
        }
    }, [loading, authenticated, router]);

    async function onSubmit(event: FormEvent) {
        event.preventDefault();
        setPending(true);
        setError(null);
        const result = await register({ email, password, displayName });
        setPending(false);
        if (!result.ok) {
            setError(result.error || '注册失败');
            return;
        }
        router.replace('/studio');
    }

    return (
        <section className="surface" style={{ maxWidth: 460, margin: '64px auto', padding: 28 }}>
            <h1 style={{ marginBottom: 8 }}>注册账号</h1>
            <p style={{ color: 'var(--muted)', marginBottom: 20 }}>默认加入公共租户。首个注册账号自动为 Owner，其余账号默认 Viewer。</p>
            <form onSubmit={onSubmit} style={{ display: 'grid', gap: 12 }}>
                <label>
                    <span>昵称</span>
                    <input
                        type="text"
                        required
                        value={displayName}
                        onChange={(e) => setDisplayName(e.target.value)}
                        style={{ width: '100%', marginTop: 6, padding: '10px 12px', border: '1px solid var(--line)', borderRadius: 10 }}
                        placeholder="你的名字"
                    />
                </label>
                <label>
                    <span>邮箱</span>
                    <input
                        type="email"
                        required
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        style={{ width: '100%', marginTop: 6, padding: '10px 12px', border: '1px solid var(--line)', borderRadius: 10 }}
                        placeholder="you@example.com"
                    />
                </label>
                <label>
                    <span>密码</span>
                    <input
                        type="password"
                        required
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        style={{ width: '100%', marginTop: 6, padding: '10px 12px', border: '1px solid var(--line)', borderRadius: 10 }}
                        placeholder="至少 8 位"
                    />
                </label>
                {error ? <p style={{ color: '#c2410c', margin: 0 }}>{error}</p> : null}
                <button
                    type="submit"
                    disabled={pending}
                    style={{
                        padding: '10px 14px',
                        borderRadius: 10,
                        border: '1px solid transparent',
                        background: 'var(--accent)',
                        color: '#fff',
                        opacity: pending ? 0.6 : 1,
                        cursor: pending ? 'not-allowed' : 'pointer'
                    }}
                >
                    {pending ? '注册中...' : '注册并进入'}
                </button>
            </form>
            <p style={{ marginTop: 14, color: 'var(--muted)' }}>
                已有账号？<Link href="/login">去登录</Link>
            </p>
        </section>
    );
}
