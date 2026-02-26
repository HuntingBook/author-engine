import { NextRequest, NextResponse } from 'next/server';

const PUBLIC_PATHS = ['/login', '/register'];

function isPublicPath(pathname: string): boolean {
    return PUBLIC_PATHS.some((item) => pathname === item || pathname.startsWith(`${item}/`));
}

function decodeJwtExp(token: string): number | null {
    try {
        const parts = token.split('.');
        if (parts.length < 2) return null;
        const payload = parts[1]
            .replace(/-/g, '+')
            .replace(/_/g, '/')
            .padEnd(Math.ceil(parts[1].length / 4) * 4, '=');
        const json = JSON.parse(atob(payload)) as { exp?: number };
        return typeof json.exp === 'number' ? json.exp : null;
    } catch {
        return null;
    }
}

function isExpiredToken(token: string): boolean {
    const exp = decodeJwtExp(token);
    if (!exp) return false;
    const nowSec = Math.floor(Date.now() / 1000);
    return exp <= nowSec + 5;
}

export function middleware(request: NextRequest) {
    const { pathname } = request.nextUrl;
    const accessToken = request.cookies.get('access_token')?.value;
    const expired = accessToken ? isExpiredToken(accessToken) : false;

    if (pathname.startsWith('/api')) {
        return NextResponse.next();
    }

    if (isPublicPath(pathname)) {
        if (accessToken && !expired) {
            return NextResponse.redirect(new URL('/studio', request.url));
        }
        if (expired) {
            const response = NextResponse.next();
            response.cookies.delete('access_token');
            response.cookies.delete('refresh_token');
            return response;
        }
        return NextResponse.next();
    }

    if (!accessToken || expired) {
        const response = NextResponse.redirect(new URL('/login', request.url));
        response.cookies.delete('access_token');
        response.cookies.delete('refresh_token');
        return response;
    }

    return NextResponse.next();
}

export const config = {
    matcher: ['/((?!_next/static|_next/image|favicon.ico).*)']
};
