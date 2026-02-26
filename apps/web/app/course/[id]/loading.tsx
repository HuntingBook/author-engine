'use client';

import { useEffect, useMemo, useState } from 'react';

export default function CourseLoadingPage() {
  const [elapsedSeconds, setElapsedSeconds] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => {
      setElapsedSeconds((prev) => prev + 1);
    }, 1000);
    return () => clearInterval(timer);
  }, []);

  const progress = useMemo(() => {
    if (elapsedSeconds <= 8) return Math.min(85, elapsedSeconds * 10);
    if (elapsedSeconds <= 20) return Math.min(95, 80 + Math.floor((elapsedSeconds - 8) * 1.2));
    return 96;
  }, [elapsedSeconds]);

  return (
    <section className="surface">
      <div className="headline-row">
        <div>
          <p className="kicker">课程工作台</p>
          <h2>正在加载课程...</h2>
          <p className="muted" style={{ marginTop: 8 }}>
            已等待 {elapsedSeconds}s，正在读取课程元数据与章节树
          </p>
          <div className="course-loading-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress}>
            <div className="course-loading-progress-bar" style={{ width: `${progress}%` }} />
          </div>
        </div>
      </div>
      <div className="course-loading-skeleton">
        <div className="skeleton-line w-70" />
        <div className="skeleton-line w-40" />
        <div className="skeleton-line w-85" />
        <div className="skeleton-block" />
      </div>
    </section>
  );
}
