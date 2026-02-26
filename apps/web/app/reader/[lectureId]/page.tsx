import { getLectureContent } from '@/lib/api';
import { ReaderWorkspace } from '@/components/reader-workspace';
import { getLectureContext } from '@/lib/api';
import Link from 'next/link';

export const dynamic = 'force-dynamic';

export default async function ReaderPage({
  params
}: {
  params: Promise<{ lectureId: string }>;
}) {
  const { lectureId } = await params;
  const lecture = await getLectureContent(lectureId);
  const context = await getLectureContext(lectureId);

  return (
    <section className="surface">
      <div className="reader-breadcrumb">
        <Link href="/library">课程库</Link>
        <span>/</span>
        {context ? <Link href={`/course/${context.courseId}`}>{context.courseName}</Link> : <span>课程</span>}
        <span>/</span>
        <span>{context?.sectionTitle || '当前大章节'}</span>
      </div>

      <div className="headline-row" style={{ marginBottom: 8 }}>
        <div>
          <p className="kicker">小节阅读</p>
          <h2>{context?.lectureTitle || `当前小节 ${lectureId}`}</h2>
        </div>
        <div className="inline-actions">
          {context?.prevLectureId ? (
            <Link href={`/reader/${context.prevLectureId}`} className="ghost-btn">
              上一小节
            </Link>
          ) : (
            <span className="ghost-btn is-disabled" aria-disabled="true">
              上一小节
            </span>
          )}
          {context?.nextLectureId ? (
            <Link href={`/reader/${context.nextLectureId}`} className="cta-btn">
              下一小节
            </Link>
          ) : (
            <span className="cta-btn is-disabled" aria-disabled="true">
              下一小节
            </span>
          )}
        </div>
      </div>

      <ReaderWorkspace
        lecture={lecture}
        lectureId={lectureId}
        lectureOrderNo={context?.lectureOrderNo ?? null}
      />
    </section>
  );
}
