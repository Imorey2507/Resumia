"""V2 public contracts. Dates retain their original precision; text is never a rule DSL."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Contact(Model):
    full_name: str = Field(default="", max_length=300)
    email: str = Field(default="", max_length=300)
    phone: str = Field(default="", max_length=100)
    city: str = Field(default="", max_length=300)
    github: str = Field(default="", max_length=500)
    linkedin: str = Field(default="", max_length=500)


def date_bounds(value):
    """Return comparable bounds only for recognized, equally precise dates."""
    for pattern in ("%Y-%m-%d", "%m/%d/%Y", "%Y-%m", "%m/%Y", "%Y"):
        try:
            parsed = datetime.strptime(value, pattern)
            precision = "day"
            if pattern in ("%Y-%m", "%m/%Y"):
                precision = "month"
            elif pattern == "%Y":
                precision = "year"
            return parsed, precision
        except ValueError:
            continue
    return None


class Period(Model):
    start: str = Field(default="", max_length=100)
    end: str = Field(default="", max_length=100)
    ongoing: bool = False

    @model_validator(mode="after")
    def order(self):
        start = date_bounds(self.start)
        end = date_bounds(self.end)
        if not self.ongoing and start and end:
            # Partial dates only impose an order when their known components conflict.
            a, a_precision = start
            b, b_precision = end
            if a.year > b.year:
                raise ValueError("结束时间不能早于开始时间")
            if (
                a_precision != "year"
                and b_precision != "year"
                and (a.year, a.month) > (b.year, b.month)
            ):
                raise ValueError("结束时间不能早于开始时间")
            if a_precision == b_precision == "day" and a > b:
                raise ValueError("结束时间不能早于开始时间")
        return self


class Record(Model):
    id: str = ""
    name: str = Field(default="", max_length=1000)
    period: Period = Field(default_factory=Period)
    description: str = Field(default="", max_length=16000)


class Skill(Model):
    id: str = ""
    name: str = Field(default="", max_length=1000)
    description: str = Field(default="", max_length=8000)


class ProfilePayload(Model):
    contact: Contact = Field(default_factory=Contact)
    education: list[Record] = Field(default_factory=list, max_length=100)
    experiences: list[Record] = Field(default_factory=list, max_length=200)
    skills: list[Skill] = Field(default_factory=list, max_length=200)


class ProfileSave(ProfilePayload):
    base_revision_id: str | None = None


class ProfileView(ProfilePayload):
    revision_id: str | None
    revision_no: int
    import_task_id: str | None = None


class ImportInput(Model):
    artifact_id: str | None = None
    text: str | None = Field(default=None, max_length=120000)

    @model_validator(mode="after")
    def exactly_one(self):
        if bool(self.artifact_id) == bool(self.text and self.text.strip()):
            raise ValueError("请提供一个非空文件或一份文本")
        return self


FieldName = Literal[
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


class Rule(Model):
    field: FieldName
    mode: Literal["hard", "preference"]
    text: str = Field(max_length=8000)


class Preferences(Model):
    employment_type: (
        Literal["internship", "part_time", "full_time", "contract"] | None
    ) = None
    target_count: int = Field(default=10, gt=0, strict=True)
    rules: list[Rule] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=16000)


class PreferencesSave(Preferences):
    base_version: int = 0


class PreferencesView(Preferences):
    version: int


class StartSearch(Model):
    preferences_version: int
    profile_revision_id: str | None = None
    replace_active: bool = False


class NewWork(Model):
    replace_active: bool = False


class Selection(Model):
    result_ids: list[str] = Field(max_length=10000)
    version: int


class Card(Model):
    grade: Literal["A", "B", "C"]
    title: str = Field(min_length=1, max_length=1000)
    organization: str = Field(min_length=1, max_length=1000)
    description: str = Field(min_length=1, max_length=20000)
    reason: str = Field(min_length=1, max_length=8000)

    @model_validator(mode="after")
    def identifiable(self):
        for field in ("title", "organization", "description", "reason"):
            if not getattr(self, field).strip():
                raise ValueError("岗位字段不能为空")
        for value in (self.title, self.organization):
            if value.strip().lower().startswith(("https://", "http://")):
                raise ValueError("岗位名称和组织不能是链接占位")
        return self


class Reference(Model):
    url: str
    title: str


class ResultView(Model):
    id: str
    position: int
    card: Card
    references: list[Reference]
    selected: bool


class SearchView(Model):
    id: str
    work_id: str
    status: Literal["searching", "target_reached", "exhausted", "paused", "cancelled"]
    target_count: int
    found_count: int
    version: int
    confirmed: bool
    task_id: str | None
    items: list[ResultView]


class Question(Model):
    id: str
    text: str


class ResumeQuestions(Model):
    questions: list[str] = Field(min_length=1, max_length=3)


class AnswersInput(Model):
    version: int
    answers: dict[str, str]


class ResumeItemView(Model):
    id: str
    work_id: str
    position: int
    title: str
    organization: str
    status: str
    phase: str
    version: int
    questions: list[Question]
    draft: dict[str, str]
    download_url: str | None
    task_id: str | None


class QueueView(Model):
    work_id: str
    items: list[ResumeItemView]
    complete: bool


class TaskView(Model):
    id: str
    kind: str
    status: str
    step: str
    message: str | None = None
    recoverable: bool = False
    unknown_response: bool = False
    profile: ProfilePayload | None = None
    model_calls: int = 0
    web_tool_calls: int = 0


class TaskAccepted(Model):
    task_id: str
    status: str


class SearchAccepted(Model):
    work_id: str
    search_id: str


class Confirmed(Model):
    work_id: str
    queue_id: str


class Step(Model):
    key: Literal["preferences", "search", "resumes"]
    label: str
    state: str


class WorkStatus(Model):
    work_id: str | None
    search_id: str | None
    queue_id: str | None
    current_step: Literal["preferences", "search", "resumes"]
    steps: list[Step]
    found_count: int
    target_count: int
    ready_count: int
    has_unfinished_queue: bool


class CompletedFile(Model):
    id: str
    title: str
    organization: str
    ready_at: str
    download_url: str


class CompletedGroup(Model):
    work_id: str
    created_at: str
    items: list[CompletedFile]


class ResumeInput(Model):
    acknowledge_unknown: bool = False


class Text(Model):
    text: str = Field(max_length=2000)
    source_ids: list[str]


class ResumeEntry(Model):
    title: Text
    subtitle: Text | None
    date_text: Text | None
    bullets: list[Text] = Field(max_length=5)


class ResumeSection(Model):
    title: str
    entries: list[ResumeEntry] = Field(max_length=10)


class ResumeBody(Model):
    sections: list[ResumeSection] = Field(min_length=1, max_length=5)
