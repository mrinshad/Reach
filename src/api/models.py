"""
Pydantic models and shared payload schemas for Reach API endpoints.
"""

from typing import List, Optional
from pydantic import BaseModel


class UpdateEmailPayload(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None
    generated_subject: Optional[str] = None
    generated_body: Optional[str] = None


class GenerateBatchPayload(BaseModel):
    post_ids: List[str]
    force: bool = False


class SendBatchPayload(BaseModel):
    post_ids: List[str]


class BatchPostActionPayload(BaseModel):
    post_ids: List[str]
    reason: Optional[str] = None
    add_to_dismissed_roles: Optional[bool] = False


class UpdateStatusPayload(BaseModel):
    status: str
    reason: Optional[str] = None
    add_to_dismissed_roles: Optional[bool] = False


class BatchStatusPayload(BaseModel):
    post_ids: List[str]
    status: str
    reason: Optional[str] = None
    add_to_dismissed_roles: Optional[bool] = False


class RejectPostPayload(BaseModel):
    reason: Optional[str] = None
    add_to_dismissed_roles: Optional[bool] = False


class SpamPostPayload(BaseModel):
    reason: Optional[str] = "Scam"


class ManualPostPayload(BaseModel):
    author_name: Optional[str] = None
    company: Optional[str] = None
    author_headline: Optional[str] = None
    title: Optional[str] = None
    full_text: Optional[str] = None
    content: Optional[str] = None
    description: Optional[str] = None
    email: Optional[str] = None
    contact_emails: Optional[List[str]] = None
    post_url: Optional[str] = None
    location: Optional[str] = None


class SettingsPayload(BaseModel):
    resume_path: Optional[str] = None
    search_query: Optional[str] = None
    search_location: Optional[str] = None
    chatgpt_url: Optional[str] = None
    chatgpt_question_url: Optional[str] = None
    pacing_min_seconds: Optional[float] = None
    pacing_max_seconds: Optional[float] = None
    headless_mode: Optional[bool] = None
    headless: Optional[bool] = None
    easy_apply_cycles: Optional[int] = None
    crawler_cycles: Optional[int] = None
    status_sync_interval: Optional[int] = None


class HeadlessTogglePayload(BaseModel):
    headless: bool


class ConcurrencyModePayload(BaseModel):
    mode: str


class ScrapePayload(BaseModel):
    source: Optional[str] = "linkedin"
    location: Optional[str] = None
    search_query: Optional[str] = None
    time_filter: Optional[str] = "24h"
    cycles: Optional[int] = None
    pacing: Optional[str] = None
    max_jobs: Optional[int] = None
    limit: Optional[int] = None


class EasyApplyBatchScrapePayload(BaseModel):
    keywords: List[str]
    location: Optional[str] = "India"
    time_filter: Optional[str] = "24h"
    max_jobs: Optional[int] = None
    cycles: Optional[int] = None
    pacing: Optional[str] = None


class LinkedInBatchScrapePayload(BaseModel):
    keywords: List[str]
    location: Optional[str] = None
    time_filter: Optional[str] = "24h"
    cycles: Optional[int] = None


class BatchScrapePayload(BaseModel):
    source: Optional[str] = "linkedin"
    keywords: List[str]
    location: Optional[str] = None
    time_filter: Optional[str] = "24h"
    cycles: Optional[int] = None
    pacing: Optional[str] = None


class SaveQuestionAnswersPayload(BaseModel):
    answers: dict


class DeleteQuestionsPayload(BaseModel):
    keys: List[str]


class CreateQuestionPayload(BaseModel):
    question: str
    category: Optional[str] = None
    answer: Optional[str] = None
    default_placeholder: Optional[str] = None
    options: Optional[List[str]] = None


class EasyApplyBatchApplyPayload(BaseModel):
    post_ids: Optional[List[str]] = None
    all_screened: bool = False
    all_ready: bool = False
    pacing: Optional[str] = "safe"




MAJOR_JOB_HUBS = [
    "San Francisco", "Seattle", "New York", "Boston", "Austin", "Los Angeles",
    "Toronto", "Vancouver", "Montreal",
    "London", "Dublin", "Amsterdam", "Berlin", "Paris", "Stockholm", "Copenhagen", "Zurich", "Munich",
    "Singapore", "Tokyo", "Seoul", "Beijing", "Shanghai", "Shenzhen", "Hong Kong",
    "Bengaluru", "Hyderabad", "Pune", "Chennai", "Mumbai", "Delhi", "Kochi",
    "Dubai", "Abu Dhabi", "Riyadh", "Doha", "Manama", "Kuwait City", "Muscat", "Tel Aviv",
    "Sydney", "Melbourne", "Auckland",
    "São Paulo", "Mexico City", "Buenos Aires",
    "Cape Town", "Johannesburg", "Nairobi", "Remote"
]

DEFAULT_OPPORTUNITY_SUBJECT = "Full-Stack Software Engineer – Job Opportunities"
DEFAULT_OPPORTUNITY_BODY = """Hi,

I’m Mohammed Rinshad, a Full-Stack Software Engineer with 3+ years of experience in web and enterprise application development.

My experience includes React, Next.js, Node.js, TypeScript, .NET Core, REST APIs, PostgreSQL, SQL Server, Azure, GCP, CI/CD, authentication, RBAC, and database design. I’ve worked on ERP, accounting, education, and enterprise applications, including both frontend and backend development.

I’m currently looking for opportunities in Frontend, Backend, Full-Stack, DevOps, or Cloud Engineering. I’m open to relocating for the right opportunity and am also interested in remote roles.

I’ve attached my resume for reference. If there are any current or upcoming openings that match my background, I’d be grateful to be considered.

Regards,
Mohammed Rinshad P
+91 98956 12423
rinshadmorayur09@gmail.com
LinkedIn: linkedin.com/in/mrinshad
GitHub: github.com/mrinshad"""


class DirectOutreachPayload(BaseModel):
    recipient_email: str
    company_name: Optional[str] = None
    location: Optional[str] = None
    subject: Optional[str] = None
    body: Optional[str] = None
    mode: Optional[str] = "send"


class ReexecuteBatchPayload(BaseModel):
    log_ids: Optional[List[str]] = None


class DeleteBatchActivityLogsPayload(BaseModel):
    log_ids: List[str]

