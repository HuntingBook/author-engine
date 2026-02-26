import { CourseDetail, LectureContent, LectureContext, JobSummary, TreeNode } from '@/lib/types';
import { headers } from 'next/headers';

async function buildServerRequestContext() {
  const headerStore = await headers();
  const host = headerStore.get('x-forwarded-host') || headerStore.get('host') || 'localhost:3000';
  const proto =
    headerStore.get('x-forwarded-proto') || (host.includes('localhost') ? 'http' : 'https');
  const cookie = headerStore.get('cookie') || '';
  return {
    baseUrl: `${proto}://${host}`,
    cookie
  };
}

async function safeFetch<T>(path: string, init?: RequestInit): Promise<T | null> {
  try {
    const isAbsolute = path.startsWith('http://') || path.startsWith('https://');
    const context = isAbsolute ? { baseUrl: '', cookie: '' } : await buildServerRequestContext();
    const url = isAbsolute ? path : context.baseUrl + path;
    const forwardedHeaders: Record<string, string> = {
      'Content-Type': 'application/json',
      ...Object.fromEntries(new Headers(init?.headers || {}).entries())
    };
    if (context.cookie) {
      forwardedHeaders.cookie = context.cookie;
    }

    const response = await fetch(url, {
      ...init,
      headers: forwardedHeaders,
      cache: 'no-store'
    });
    if (!response.ok) {
      return null;
    }
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

async function safeFetchWithMeta<T>(
  path: string,
  init?: RequestInit
): Promise<{ data: T | null; status: number | null }> {
  try {
    const isAbsolute = path.startsWith('http://') || path.startsWith('https://');
    const context = isAbsolute ? { baseUrl: '', cookie: '' } : await buildServerRequestContext();
    const url = isAbsolute ? path : context.baseUrl + path;
    const forwardedHeaders: Record<string, string> = {
      'Content-Type': 'application/json',
      ...Object.fromEntries(new Headers(init?.headers || {}).entries())
    };
    if (context.cookie) {
      forwardedHeaders.cookie = context.cookie;
    }
    const response = await fetch(url, {
      ...init,
      headers: forwardedHeaders,
      cache: 'no-store'
    });
    if (!response.ok) {
      return { data: null, status: response.status };
    }
    const data = (await response.json()) as T;
    return { data, status: response.status };
  } catch {
    return { data: null, status: null };
  }
}

export async function getLibraryTree(): Promise<TreeNode[]> {
  const data = await safeFetch<{ categories: TreeNode[] }>('/api/library/tree');
  if (data?.categories) {
    return data.categories;
  }
  return [];
}

export async function getCourseTree(courseId: string): Promise<TreeNode | null> {
  const categories = await getLibraryTree();
  for (const category of categories) {
    const found = category.courses?.find((course) => course.id === courseId);
    if (found) {
      return {
        id: category.id,
        name: category.name,
        courses: [found]
      };
    }
  }
  return null;
}

export async function getCourseDetail(courseId: string): Promise<CourseDetail | null> {
  return safeFetch<CourseDetail>(`/api/courses/${courseId}`);
}

export async function getCourseDetailWithStatus(
  courseId: string
): Promise<{ course: CourseDetail | null; status: number | null }> {
  const { data, status } = await safeFetchWithMeta<CourseDetail>(`/api/courses/${courseId}`);
  return { course: data, status };
}

export async function getLectureContent(lectureId: string): Promise<LectureContent> {
  const data = await safeFetch<LectureContent>(`/api/lectures/${lectureId}`);
  if (data) {
    return data;
  }
  return {
    lectureId,
    status: 'READY',
    fromCache: false,
    markdown: null,
    quality: null,
    cost: null,
    generation: null
  };
}

export async function getLectureContext(lectureId: string): Promise<LectureContext | null> {
  return safeFetch<LectureContext>(`/api/lectures/${lectureId}/context`);
}

export async function getJobs(): Promise<JobSummary[]> {
  const data = await safeFetch<{ jobs: JobSummary[] }>('/api/jobs');
  if (data?.jobs) {
    return data.jobs;
  }
  return [];
}

export async function getStudioOverview(): Promise<{
  running: number;
  failed: number;
  totalCourses: number;
  totalLectures: number;
  totalCachedChapters: number;
  cacheHitRate: number;
  todayCostUsd: number;
}> {
  const data = await safeFetch<{
    running: number;
    failed: number;
    totalCourses: number;
    totalLectures: number;
    totalCachedChapters: number;
    cacheHitRate: number;
    todayCostUsd: number;
  }>('/api/studio/overview');
  if (data) {
    return data;
  }
  return {
    running: 0,
    failed: 0,
    totalCourses: 0,
    totalLectures: 0,
    totalCachedChapters: 0,
    cacheHitRate: 0,
    todayCostUsd: 0
  };
}
