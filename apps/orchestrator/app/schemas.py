from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ScanResponse(BaseModel):
    categories: int
    courses: int
    sections: int
    lectures: int


class ScanProgressResponse(BaseModel):
    status: str
    phase: str
    message: str | None = None
    startedAt: datetime | None = None
    finishedAt: datetime | None = None
    elapsedSeconds: int = 0
    totalCategories: int = 0
    scannedCategories: int = 0
    totalCourses: int = 0
    scannedCourses: int = 0


class LectureTree(BaseModel):
    id: UUID
    title: str
    titleZh: str | None = None
    orderNo: int
    status: str
    hasCache: bool


class SectionTree(BaseModel):
    id: UUID
    title: str
    titleZh: str | None = None
    orderNo: int
    lectures: list[LectureTree]


class CourseTree(BaseModel):
    id: UUID
    name: str
    status: str
    sections: list[SectionTree]


class CourseDetailResponse(BaseModel):
    id: UUID
    name: str
    status: str
    categoryId: UUID
    categoryName: str
    fullScriptPath: str | None
    outlineSource: str
    overviewMarkdown: str | None
    overviewMarkdownZh: str | None
    sections: list[SectionTree]


class CourseOverviewUpdateRequest(BaseModel):
    overviewMarkdownZh: str


class OutlineLectureUpdate(BaseModel):
    id: UUID
    titleZh: str


class OutlineSectionUpdate(BaseModel):
    id: UUID
    titleZh: str
    lectures: list[OutlineLectureUpdate] = Field(default_factory=list)


class CourseOutlineUpdateRequest(BaseModel):
    sections: list[OutlineSectionUpdate] = Field(default_factory=list)


class CategoryTree(BaseModel):
    id: UUID
    name: str
    path: str
    courses: list[CourseTree]


class LibraryTreeResponse(BaseModel):
    categories: list[CategoryTree]


class QualityIssueHint(BaseModel):
    issue: str
    snippet: str | None = None
    locatable: bool = False


class QualityGateResult(BaseModel):
    passed: bool
    score: float
    issues: list[str] = Field(default_factory=list)
    hints: list[QualityIssueHint] = Field(default_factory=list)
    needsReview: bool


class CostBreakdown(BaseModel):
    tokenIn: int
    tokenOut: int
    estimatedUsd: float
    modelProfile: str


class LectureGenerationMeta(BaseModel):
    versionNo: int | None = None
    versionCreatedAt: datetime | None = None
    lastGeneratedAt: datetime | None = None
    lastRegeneratedAt: datetime | None = None
    contentUpdatedAt: datetime | None = None


class LectureContentResponse(BaseModel):
    lectureId: UUID
    status: str
    fromCache: bool
    markdown: str | None
    quality: QualityGateResult | None
    cost: CostBreakdown | None
    generation: LectureGenerationMeta | None = None


class EnqueueResponse(BaseModel):
    jobId: UUID
    status: str


class ExportRequest(BaseModel):
    lectureId: UUID | None = None
    courseId: UUID | None = None
    format: Literal['pdf', 'md'] = 'pdf'


class JobSummary(BaseModel):
    id: UUID
    type: str
    status: str
    lectureId: UUID | None = None
    courseId: UUID | None = None
    message: str | None = None
    createdAt: datetime
    updatedAt: datetime


class JobsResponse(BaseModel):
    jobs: list[JobSummary]
