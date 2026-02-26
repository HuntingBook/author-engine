'use client';

import Link from 'next/link';
import { FormEvent, useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useAuth } from '@/lib/auth';

export default function LoginPage() {
    const router = useRouter();
    const { login, authenticated, loading } = useAuth();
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
        const result = await login(email, password);
        setPending(false);
        if (!result.ok) {
            setError(result.error || '登录失败');
            return;
        }
        router.replace('/studio');
    }

    return (
        <section className="surface" style={{ maxWidth: 460, margin: '64px auto', padding: 28 }}>
            <h1 style={{ marginBottom: 8 }}>登录工作台</h1>
            <p style={{ color: 'var(--muted)', marginBottom: 20 }}>登录后可访问租户内课程与生产任务。</p>
            <form onSubmit={onSubmit} style={{ display: 'grid', gap: 12 }}>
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
                        placeholder="输入密码"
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
                    {pending ? '登录中...' : '登录'}
                </button>
            </form>
            <p style={{ marginTop: 14, color: 'var(--muted)' }}>
                没有账号？<Link href="/register">去注册</Link>
            </p>
        </section>
    );
}
