from app.models.candidate import (
    Candidate,
    CandidateCertification,
    CandidateExperience,
    CandidateProject,
    CandidateSkill,
)
from app.models.job import (
    Job,
    JobLevelEnum,
    JobSkill,
    JobStatusEnum,
    RawJob,
    RawJobStatusEnum,
    Skill,
    SkillAlias,
    SkillCategoryEnum,
    WorkModeEnum,
)
from app.models.match import JobMatch
from app.models.refresh_token import RefreshToken
from app.models.resume import (
    ApplicationChannelEnum,
    ApplicationLog,
    ApplicationStatusEnum,
    CoverLetter,
    EvidenceMap,
    ResumeStatusEnum,
    TailoredResume,
)
from app.models.saved_job import SavedJob
from app.models.user import User

__all__ = [
    # Auth & Identity Models (Web-First)
    "User",
    "RefreshToken",
    "SavedJob",

    # Candidate Models (Phase 1)
    "Candidate",
    "CandidateSkill",
    "CandidateExperience",
    "CandidateProject",
    "CandidateCertification",
    # Job Collection Models (Phase 2)
    "WorkModeEnum",
    "JobLevelEnum",
    "JobStatusEnum",
    "RawJobStatusEnum",
    "SkillCategoryEnum",
    "RawJob",
    "Job",
    "Skill",
    "SkillAlias",
    "JobSkill",
    # Match Models (Phase 3)
    "JobMatch",
    # Resume & Application Models (Phase 4)
    "ResumeStatusEnum",
    "ApplicationStatusEnum",
    "ApplicationChannelEnum",
    "TailoredResume",
    "EvidenceMap",
    "CoverLetter",
    "ApplicationLog",
]


