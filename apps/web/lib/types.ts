export type TreeNode = {
  id: string;
  name: string;
  path?: string;
  courses?: CourseNode[];
};

export type CourseNode = {
  id: string;
  name: string;
  status: string;
  sections: SectionNode[];
};

export type CourseDetail = CourseNode & {
  categoryId: string;
  categoryName: string;
  fullScriptPath: string | null;
  outlineSource: 'markdown' | 'captions' | 'none' | string;
  overviewMarkdown: string | null;
  overviewMarkdownZh: string | null;
};

export type SectionNode = {
  id: string;
  title: string;
  titleZh?: string | null;
  orderNo: number;
  lectures: LectureNode[];
};

export type LectureNode = {
  id: string;
  title: string;
  titleZh?: string | null;
  orderNo: number;
  status: string;
  hasCache: boolean;
};

export type LectureContent = {
  lectureId: string;
  status: string;
  fromCache: boolean;
  markdown: string | null;
  quality: {
    passed: boolean;
    score: number;
    issues: string[];
    hints: Array<{
      issue: string;
      snippet: string | null;
      locatable: boolean;
    }>;
    needsReview: boolean;
  } | null;
  cost: {
    tokenIn: number;
    tokenOut: number;
    estimatedUsd: number;
    modelProfile: string;
  } | null;
  generation: {
    versionNo: number | null;
    versionCreatedAt: string | null;
    lastGeneratedAt: string | null;
    lastRegeneratedAt: string | null;
    contentUpdatedAt: string | null;
  } | null;
};

export type LectureContext = {
  lectureId: string;
  lectureTitle: string;
  lectureOrderNo?: number | null;
  sectionId: string;
  sectionTitle: string;
  courseId: string;
  courseName: string;
  prevLectureId?: string | null;
  prevLectureTitle?: string | null;
  nextLectureId?: string | null;
  nextLectureTitle?: string | null;
};

export type JobSummary = {
  id: string;
  type: 'GENERATE_LECTURE' | 'GENERATE_BATCH' | 'EXPORT';
  status: string;
  stage?: string;
  lectureId?: string;
  lectureTitle?: string;
  sectionId?: string;
  sectionTitle?: string;
  courseId?: string;
  courseName?: string;
  message?: string;
  createdAt: string;
  startedAt?: string | null;
  finishedAt?: string | null;
  lastActionAt?: string | null;
  updatedAt: string;
};
