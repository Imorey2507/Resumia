"""HTTP view types are the source for generated TypeScript DTOs."""

from typing import Literal, Generic, TypeVar
from pydantic import BaseModel, JsonValue, Field
from app.schemas.domain import (
    Basic,
    Knowledge,
    Criteria,
    ResumeDocument,
    Question,
    FactRef,
)

T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):
    data: T
    request_id: str


class ProfileView(BaseModel):
    revision_id: str | None
    revision_no: int
    basic: Basic
    knowledge: Knowledge
    writing_style_md: str


class PreferencesView(BaseModel):
    version: int
    criteria: Criteria


class TaskAccepted(BaseModel):
    task_id: str
    status: str
    application_id: str | None = None
    forked_from: str | None = None


class TaskView(BaseModel):
    id: str
    kind: str
    status: str
    step: str
    input: dict[str, JsonValue]
    checkpoint: dict[str, JsonValue]
    result: dict[str, JsonValue]
    error: dict[str, JsonValue] | None
    attempt_no: int
    created_at: str
    updated_at: str
    progress: dict[str, JsonValue] = {}


class QuoteRef(BaseModel):
    source_id: str
    start: int
    end: int
    quote: str


class JobSnapshot(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    raw_text: str
    completeness: str
    source_kind: str
    source_url: str | None
    application_url: str | None
    open_status: str
    open_evidence: dict[str, JsonValue] | None
    fetched_at: str | None = None
    provider: str | None = None
    tenant: str | None = None
    external_job_id: str | None = None
    raw_format: str = "plain_text"
    final_url: str | None = None
    locations: list[str] = []
    posted_date: str | None = None
    deadline: str | None = None


class RequirementView(BaseModel):
    id: str | None = None
    category: str
    strength: str
    text: str
    quote: str
    source_refs: list[QuoteRef] = []
    normalized_value: dict[str, JsonValue] | None = None


class ResponsibilityView(BaseModel):
    id: str
    text: str
    keywords: list[str]
    source_refs: list[QuoteRef]


class KeywordView(BaseModel):
    term: str
    importance: str
    requirement_ids: list[str]
    source_refs: list[QuoteRef]


class ReasonView(BaseModel):
    text: str
    assessment_ids: list[str]
    criterion_ids: list[str]


class AnalysisView(BaseModel):
    company: str | None
    title: str | None
    locations: list[str]
    work_mode: str = "unknown"
    employment_type: str = "unknown"
    employment_type_quote: str | None = None
    requirements: list[RequirementView]
    responsibilities: list[ResponsibilityView]
    keywords: list[KeywordView]
    application_channel: str = "unknown"
    application_url: str | None = None
    unknowns: list[dict[str, str]] = []


class AssessmentView(BaseModel):
    id: str | None = None
    requirement_index: int | None
    requirement_id: str | None = None
    criterion_id: str | None
    status: str
    relation: str = "none"
    fact_ids: list[str]
    fact_refs: list[FactRef] = []
    source_refs: list[QuoteRef] = []
    explanation: str


class MatchingView(BaseModel):
    assessments: list[AssessmentView]
    profile_fit: str
    preference_fit: str
    resume_reasons: list[ReasonView]
    preference_reasons: list[ReasonView]
    gaps: list[str]
    eligibility: str = "pending"
    priority: str | None = None
    missing_items: list[dict[str, str]] = []
    optional_items: list[dict[str, str]] = []
    known_information: list[str] = []
    sort_tuple: list[int | str] = []


class JobView(BaseModel):
    id: str
    title: str
    company: str
    location_text: str | None
    application_url: str | None
    source_url: str | None
    latest_snapshot_id: str
    latest_evaluation_id: str
    priority: str | None
    eligibility: str
    profile_revision_id: str
    criteria: Criteria
    snapshot: JobSnapshot
    analysis: AnalysisView
    matching: MatchingView
    stale_reasons: list[str]
    preparation_state: str = "not_started"
    main_gap: str | None = None
    deadline: str | None = None
    criteria_label: str = "本次保存的匹配条件"
    evaluated_at: str | None = None


class ReviewIssueView(BaseModel):
    severity: str
    target_path: str
    message: str


class ContentReviewView(BaseModel):
    issues: list[ReviewIssueView]
    scope: str = "content"
    conclusion: str | None = None
    checked_content_hash: str | None = None
    keyword_coverage: list[dict[str, JsonValue]] = []


class FileReviewView(BaseModel):
    status: str
    page_count: int | None = None
    text_extractable: bool | None = None
    errors: list[str] = []
    artifact_id: str | None = None
    missing_text_ids: list[str] = []
    clipped_text_ids: list[str] = []


class ResumeReviewView(BaseModel):
    content_hash: str
    content_review: ContentReviewView
    file_review: FileReviewView | None


class ResumeView(BaseModel):
    id: str
    job_id: str
    job_snapshot_id: str
    profile_revision_id: str
    version_no: int
    parent_id: str | None
    origin: str
    content: ResumeDocument
    review: ResumeReviewView
    review_status: str
    pdf_artifact_id: str | None
    export_allowed: bool
    stale_reasons: list[str]
    created_at: str


class SourceScope(BaseModel):
    kind: str | None = None
    url: str | None = None
    acquired_at: str | None = None
    completeness: str
    limitations: list[str]
    omitted_personal_text_count: int = 0


class AnswerView(BaseModel):
    question_id: str
    text: str | None
    selected_option_ids: list[str]
    recommendation: str
    rationale: str
    fact_ids: list[str]
    fact_refs: list[FactRef] = []
    state: str
    done: bool
    stale: bool = False
    word_count: int = 0
    character_count: int = 0


class ApplicationView(BaseModel):
    id: str
    job_id: str
    resume_version_id: str
    version: int
    status: str
    display_status: str
    criteria: Criteria
    questions: list[Question]
    answers: list[AnswerView]
    source_scope: SourceScope
    stale_reasons: list[str]
    active_submission_event_id: str | None
    acknowledged_manual_items: list[str] = []
    forked_from: str | None = None
    created_at: str
    updated_at: str
    job: JobView | None = None


class UserView(BaseModel):
    id: str
    username: str
    display_name: str
    role: Literal["admin", "user"]
    enabled: bool


class SessionView(BaseModel):
    user: UserView
    csrf_token: str


class SettingsView(BaseModel):
    llm_model: str
    openai_configured: bool
    search_configured: bool
    provider: str
    search_provider: str
    search_model: str
    data_usage_notice: str


class CandidateSummary(BaseModel):
    reasons: list[str] = []
    missing_items: list[str] = []
    resume_reasons: list[str] = []
    preference_reasons: list[str] = []
    error_code: str | None = None
    actions: list[str] = []
    known_information: list[str] = []
    optional_items: list[str] = []


class CandidateView(BaseModel):
    id: str
    task_id: str
    source_url: str | None
    title: str | None
    company: str | None
    outcome: str
    summary: CandidateSummary


class Capabilities(BaseModel):
    llm: bool
    search: bool
    browser_read: bool
    mcp: bool


class HealthView(BaseModel):
    database_ok: bool
    capabilities: Capabilities
    demo_mode: bool


class WorkStep(BaseModel):
    key: str
    label: str
    state: Literal[
        "waiting",
        "active",
        "needs_input",
        "completed",
        "failed",
        "partial",
        "cancelled",
    ]


class WorkRun(BaseModel):
    id: str
    title: str
    status: str
    created_at: str
    updated_at: str


class WorkCounts(BaseModel):
    qualified: int
    pending: int
    resumes: int
    published: int


class WorkStatus(BaseModel):
    work: WorkRun
    steps: list[WorkStep]
    counts: WorkCounts
    publishable_resume_ids: list[str]


class PublicationSnapshot(BaseModel):
    resume: ResumeView
    job: JobView
    publication_scope: str


class PublicationView(BaseModel):
    id: str
    work_id: str
    resume_id: str
    snapshot: PublicationSnapshot
    created_at: str
