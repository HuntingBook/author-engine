import Link from 'next/link';
import { redirect } from 'next/navigation';
import { CourseWorkspace } from '@/components/course-workspace';
import { getCourseDetailWithStatus } from '@/lib/api';

export const dynamic = 'force-dynamic';

export default async function CoursePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const { course, status } = await getCourseDetailWithStatus(id);

  if (status === 401 || status === 403) {
    redirect('/login');
  }

  if (!course) {
    const reason =
      status === 404
        ? '课程不存在或已被删除，请返回课程库重新选择。'
        : status === 504
          ? '请求超时，请检查 orchestrator-api / PostgreSQL 连接后重试。'
          : status
            ? `后端返回异常状态（HTTP ${status}）。请重试或检查服务日志。`
            : '请求未成功返回，请检查 web 与 orchestrator-api 网络连通性。';
    return (
      <section className="surface">
        <div className="headline-row">
          <div>
            <p className="kicker">课程工作台</p>
            <h2>课程加载失败</h2>
            <p className="muted" style={{ marginTop: 8 }}>
              {reason}
            </p>
          </div>
          <div className="inline-actions">
            <Link href={`/course/${id}`} className="ghost-btn">
              重试加载
            </Link>
            <Link href="/library" className="cta-btn">
              返回课程库
            </Link>
          </div>
        </div>
      </section>
    );
  }
  return <CourseWorkspace initialCourse={course} />;
}
