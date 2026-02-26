import type { Metadata } from 'next';
import { Noto_Sans_SC, Noto_Serif_SC } from 'next/font/google';
import { AppShell } from '@/components/app-shell';
import { Providers } from '@/components/providers';
import { CommandPalette } from '@/components/command-palette';
import './globals.css';

const bodyFont = Noto_Sans_SC({
  subsets: ['latin'],
  weight: ['400', '500', '700'],
  variable: '--font-body'
});

const displayFont = Noto_Serif_SC({
  subsets: ['latin'],
  weight: ['500', '700'],
  variable: '--font-display'
});

export const metadata: Metadata = {
  title: 'Author Engine | 智著平台',
  description: '基于多 Agent 编排与 DAG 调度的企业级书籍生产平台'
};

export default function RootLayout({
  children
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body className={`${bodyFont.variable} ${displayFont.variable}`}>
        <Providers>
          <CommandPalette />
          <AppShell>{children}</AppShell>
        </Providers>
      </body>
    </html>
  );
}
