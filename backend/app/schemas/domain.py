from typing import Any, Literal
import math
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Strict):
    kind: Literal["user_input", "import"]
    artifact_id: str | None = None
    locator: str | None = None
    original_text: str | None = None


class Fact(Strict):
    id: str
    field: str
    value: Any
    state: Literal["confirmed", "pending"]
    source: Source


class Group(Strict):
    id: str
    facts: list[Fact]


class Experience(Group):
    kind: Literal["research", "project", "work"]


class Skill(Group):
    experience_ids: list[str] = []


class Basic(Strict):
    schema_version: Literal["1.0"] = "1.0"
    contact: list[Fact] = []
    education: list[Group] = []
    application_facts: list[Fact] = []


class Knowledge(Strict):
    schema_version: Literal["1.0"] = "1.0"
    experiences: list[Experience] = []
    skills: list[Skill] = []
    awards: list[Group] = []


class ProfileSave(Strict):
    base_revision_id: str | None
    basic: Basic
    knowledge: Knowledge
    writing_style_md: str = Field(default="", max_length=8000)

    @model_validator(mode="after")
    def validate_facts(self):
        from uuid import UUID

        identifiers = set()
        groups = list(self.basic.education)
        groups.extend(self.knowledge.experiences)
        groups.extend(self.knowledge.skills)
        groups.extend(self.knowledge.awards)
        facts = list(self.basic.contact)
        facts.extend(self.basic.application_facts)
        for group in groups:
            UUID(group.id)
            if group.id in identifiers:
                raise ValueError("资料中存在重复的经历 ID")
            identifiers.add(group.id)
            facts.extend(group.facts)
        for fact in facts:
            UUID(fact.id)
            if fact.id in identifiers:
                raise ValueError("资料中存在重复的事实 ID")
            identifiers.add(fact.id)
        if len(self.knowledge.model_dump_json()) > 120000:
            raise ValueError("知识库超过 120000 字符，请精简资料")
        bool_fields = (
            "work_authorized_us",
            "sponsorship_now_required",
            "sponsorship_future_required",
        )
        for fact in self.basic.application_facts:
            if (
                fact.field in bool_fields
                and fact.value is not None
                and type(fact.value) is not bool
            ):
                raise ValueError("资格事实必须为 true、false 或 null")
        experience_ids = set()
        for experience in self.knowledge.experiences:
            experience_ids.add(experience.id)
        for skill in self.knowledge.skills:
            for experience_id in skill.experience_ids:
                if experience_id not in experience_ids:
                    raise ValueError("技能关联了不存在的经历")
        return self


class Criterion(Strict):
    id: str
    field: Literal[
        "role",
        "industry",
        "location",
        "work_mode",
        "start_date",
        "end_date",
        "duration_weeks",
        "graduation_date",
        "work_authorization",
        "sponsorship",
        "pay",
        "company_exclusion",
        "published_date",
    ]
    mode: Literal["hard", "preference"]
    operator: Literal[
        "any_of",
        "none_of",
        "equals",
        "on_or_after",
        "on_or_before",
        "at_least",
        "range",
    ]
    value: Any
    weight: Literal["important", "normal"] | None = None

    @model_validator(mode="after")
    def validate_value(self):
        from datetime import date

        list_fields = ("role", "industry", "location", "company_exclusion")
        if self.field in list_fields:
            if not isinstance(self.value, list) or not self.value:
                raise ValueError("方向、主题、地区及排除项需要非空列表")
            for value in self.value:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("条件列表需要有效文本")
        if self.field == "start_date":
            self.operator = "on_or_after"
        if self.field == "end_date":
            self.operator = "on_or_before"
        if self.field in (
            "start_date",
            "end_date",
            "graduation_date",
            "published_date",
        ):
            dates = self.value if self.operator == "range" else [self.value]
            if not isinstance(dates, list) or not dates:
                raise ValueError("日期需要 YYYY-MM-DD")
            for value in dates:
                if not isinstance(value, str):
                    raise ValueError("日期需要 YYYY-MM-DD")
                date.fromisoformat(value)
        if self.field == "duration_weeks" and (
            type(self.value) not in (int, float)
            or not math.isfinite(self.value)
            or self.value <= 0
        ):
            raise ValueError("周数必须为正数")
        if self.field == "pay":
            if not isinstance(self.value, dict) or not all(
                key in self.value for key in ("amount", "currency", "unit")
            ):
                raise ValueError("薪酬必须包含 amount、currency 和 unit")
        if self.field == "company_exclusion" and (
            self.mode != "hard" or self.operator != "none_of"
        ):
            raise ValueError("公司排除项固定为硬限制 none_of")
        if self.mode == "hard" and self.weight is not None:
            raise ValueError("硬条件不设置偏好权重")
        return self


class Criteria(Strict):
    schema_version: Literal["1.0"] = "1.0"
    rules: list[Criterion] = []
    employment_type: (
        Literal["internship", "part_time", "full_time", "contract"] | None
    ) = None
    target_qualified: int = Field(default=10, ge=1, le=200)
    max_items: int = Field(default=50, ge=1, le=200)
    max_rounds: int = Field(default=5, ge=1, le=10)

    @model_validator(mode="after")
    def validate_window(self):
        if self.target_qualified > self.max_items:
            raise ValueError("目标合格数不能超过搜索条目上限")
        earliest = None
        latest = None
        for rule in self.rules:
            if rule.field == "start_date":
                earliest = rule.value
            if rule.field == "end_date":
                latest = rule.value
        if latest and earliest and latest < earliest:
            raise ValueError("最晚结束日期不能早于最早可入职日期")
        if latest and self.employment_type not in (None, "internship"):
            raise ValueError("最晚实习结束日期仅用于实习分类")
        return self


class PreferencesSave(Strict):
    base_version: int
    criteria: Criteria


class ImportJob(Strict):
    profile_revision_id: str
    criteria: Criteria
    url: str | None = None
    jd_text: str | None = Field(default=None, max_length=120000)
    declared_complete: bool = False
    user_reported_open: bool | None = None


class SearchRequest(Strict):
    profile_revision_id: str
    criteria: Criteria


# Model outputs use fixed, bounded structures. Evidence is checked again in services.
class ExtractedFact(Strict):
    field: str
    value_text: str
    quote: str
    group: Literal[
        "contact",
        "education",
        "application_facts",
        "project",
        "research",
        "work",
        "skills",
        "awards",
    ]
    group_title: str


class ProfileExtraction(Strict):
    facts: list[ExtractedFact]


class Requirement(Strict):
    text: str
    strength: Literal["required", "preferred"]
    category: str
    quote: str
    normalized_value: "NormalizedValue | None" = None


class Analysis(Strict):
    company: str | None
    title: str | None
    locations: list[str]
    work_mode: Literal["onsite", "hybrid", "remote", "unknown"] = "unknown"
    employment_type: Literal[
        "internship", "part_time", "full_time", "contract", "unknown"
    ] = "unknown"
    employment_type_quote: str | None = None
    requirements: list[Requirement]
    responsibilities: list[str]
    keywords: list[str]
    deadline: str | None = None
    deadline_quote: str | None = None
    posted_date: str | None = None
    posted_date_quote: str | None = None


class Assessment(Strict):
    requirement_index: int | None
    criterion_id: str | None
    status: Literal["meets", "conflict", "unknown", "limited"]
    fact_ids: list[str]
    explanation: str


class ReasonProposal(Strict):
    text: str
    assessment_indices: list[int]
    criterion_ids: list[str]


class Matching(Strict):
    assessments: list[Assessment]
    profile_fit: Literal["direct", "transferable", "limited"]
    preference_fit: Literal["strong", "moderate", "weak"]
    resume_reasons: list[ReasonProposal]
    preference_reasons: list[ReasonProposal]
    gaps: list[str]


class FactRef(Strict):
    profile_revision_id: str
    fact_id: str


class SupportedText(Strict):
    id: str
    text: str = Field(max_length=1000)
    fact_refs: list[FactRef]


class Header(Strict):
    full_name: SupportedText
    contacts: list[SupportedText]


class Entry(Strict):
    id: str
    title: SupportedText
    subtitle: SupportedText | None
    date_text: SupportedText | None
    bullets: list[SupportedText] = Field(max_length=5)


class Section(Strict):
    id: str
    kind: Literal["education", "experience", "projects", "skills", "awards"]
    title: str
    entries: list[Entry] = Field(max_length=8)


class ResumeDocument(Strict):
    schema_version: Literal["1.0"]
    language: Literal["en"]
    header: Header
    sections: list[Section] = Field(max_length=6)


class ReviewIssue(Strict):
    severity: Literal["blocker", "advice"]
    target_path: str
    message: str


class Review(Strict):
    issues: list[ReviewIssue]


class Option(Strict):
    id: str
    text: str
    disabled: bool


class TextLimits(Strict):
    unit: Literal["words", "characters"]
    maximum: int = Field(gt=0)
    minimum: int | None


class QuestionOrigin(Strict):
    kind: Literal["page", "paste"]
    url: str | None
    field_key: str | None
    original_fragment: str


class Question(Strict):
    id: str
    original_text: str
    kind: Literal[
        "personal_text",
        "open_text",
        "single_choice",
        "multi_choice",
        "select",
        "upload",
        "declaration",
        "unknown",
    ]
    required: bool | None
    options: list[Option]
    option_completeness: Literal["complete", "partial", "unknown", "not_applicable"]
    maximum_characters: int | None
    help_text: str | None = None
    limits: TextLimits | None = None
    min_select: int | None = None
    max_select: int | None = None
    source: QuestionOrigin | None = None


class Questions(Strict):
    questions: list[Question]


class Answer(Strict):
    question_id: str
    text: str | None
    selected_option_ids: list[str]
    recommendation: Literal[
        "fact_based", "preference_based", "needs_confirmation", "not_applicable"
    ]
    rationale: str
    fact_ids: list[str]


class Answers(Strict):
    answers: list[Answer]


class GenerateRequest(Strict):
    job_ids: list[str] = Field(min_length=1, max_length=10)
    profile_revision_id: str


class ApplicationCreate(Strict):
    job_id: str
    resume_version_id: str
    criteria: Criteria


class QuestionSource(Strict):
    kind: Literal["paste", "page"]
    url: str | None = None
    text: str | None = None


class Prepare(Strict):
    base_version: int
    source: QuestionSource


class AnswerEdit(Strict):
    base_version: int
    text: str | None
    selected_option_ids: list[str]
    done: bool
    user_decided: bool


class Submission(Strict):
    base_version: int
    submitted_at: str | None = None
    note: str | None = None
    receipt_reference: str | None = None


class ApplicationPatch(Strict):
    base_version: int
    status: Literal["preparing", "paused"] | None = None
    acknowledged_manual_items: list[str] | None = None
    user_declares_scope_complete: bool | None = None
    resume_version_id: str | None = None


class NormalizedValue(Strict):
    kind: str
    text: str
    start_date: str | None
    end_date: str | None
    amount: float | None
    unit: str | None
    currency: str | None


class ParseRule(Strict):
    field: str
    mode: Literal["hard", "preference"]
    operator: str
    value_json: str
    weight: Literal["important", "normal"] | None


class ParsedCriteria(Strict):
    rules: list[ParseRule]
    ambiguities: list[str]
    employment_type: (
        Literal["internship", "part_time", "full_time", "contract"] | None
    ) = None


class ProfileImport(Strict):
    artifact_id: str | None = None
    text: str | None = Field(default=None, max_length=120000)


class ResumeEdit(Strict):
    content: ResumeDocument


class RevisionRequest(Strict):
    instruction: str = Field(min_length=1, max_length=8000)


class ResumeTaskRequest(Strict):
    retry_failed_only: bool = True
    add_budget: bool = False


class Regenerate(Strict):
    base_version: int
    question_ids: list[str] = Field(min_length=1, max_length=100)
    instruction: str | None = Field(default=None, max_length=8000)


class Adoption(Strict):
    base_version: int
    task_id: str
    question_ids: list[str] = Field(min_length=1, max_length=100)


class Correction(Strict):
    event_id: str
    reason: str = Field(min_length=1, max_length=2000)
    replacement_status: Literal["preparing", "paused"]


Requirement.model_rebuild()
