"""All ORM models. Import from here so Alembic and the app see the full metadata."""

from paralax.db.models.accounts import (
    AccountAction,
    AccountPool,
    CapacityPlan,
    SendingAccount,
    SendingDomain,
    User,
    WhatsAppNumberCheck,
)
from paralax.db.models.campaigns import Brief, Campaign, CampaignAttachment, NumberAllowlist
from paralax.db.models.chat import ActivityLine, AgentPause, ChatMessage, OwnerNote
from paralax.db.models.control import (
    Alert,
    Approval,
    CompliancePack,
    Decision,
    DecisionLog,
    ErasureRequest,
    Event,
    HandoverCheck,
    HumanTask,
    LawfulBasisRecord,
    Policy,
    Suppression,
)
from paralax.db.models.evidence import Evidence, Finding, Report
from paralax.db.models.kpi import EvalRun, KpiDefinition, KpiSnapshot, PlaybookVersion
from paralax.db.models.market import CampaignCompany, Company, ContactPoint, Industry, Lead, Person
from paralax.db.models.messages import (
    ForeignThread,
    Message,
    MessageBatch,
    MessageClaim,
    SendAttempt,
    Sequence,
    Thread,
)
from paralax.db.models.ops import AdapterBinding, AdapterCall, Heartbeat, Job, KillSwitch
from paralax.db.models.projects import (
    BudgetReservation,
    ClientProject,
    CompanyEmbedding,
    CompanySourceObservation,
    CreationSession,
    ProjectProfileVersion,
    SiteResource,
    SiteSnapshot,
    SnapshotHostPace,
    WorkflowBudget,
)
from paralax.db.models.research import ResearchEnquiry
from paralax.db.models.research_plan import ResearchPlan
from paralax.db.models.summary import CompanySummary
from paralax.db.models.trail import PlaybookSnapshot, TrailOutput, TrailStep
from paralax.db.models.workflow_addons import ImportRowAudit, ProspectExclusion, WorkflowOperation

__all__ = [
    "ImportRowAudit",
    "ProspectExclusion",
    "WorkflowOperation",
    "BudgetReservation",
    "ClientProject",
    "CompanyEmbedding",
    "CompanySourceObservation",
    "CreationSession",
    "ProjectProfileVersion",
    "SiteResource",
    "SiteSnapshot",
    "SnapshotHostPace",
    "WorkflowBudget",
    "PlaybookSnapshot",
    "TrailOutput",
    "TrailStep",
    "AccountAction",
    "AccountPool",
    "ActivityLine",
    "AdapterBinding",
    "AdapterCall",
    "AgentPause",
    "Alert",
    "Approval",
    "Brief",
    "Campaign",
    "CampaignAttachment",
    "CampaignCompany",
    "CapacityPlan",
    "ChatMessage",
    "Company",
    "CompanySummary",
    "CompliancePack",
    "ContactPoint",
    "Decision",
    "DecisionLog",
    "ErasureRequest",
    "EvalRun",
    "Event",
    "Evidence",
    "Finding",
    "ForeignThread",
    "HandoverCheck",
    "Heartbeat",
    "HumanTask",
    "Industry",
    "Job",
    "KillSwitch",
    "KpiDefinition",
    "KpiSnapshot",
    "LawfulBasisRecord",
    "Lead",
    "Message",
    "MessageBatch",
    "MessageClaim",
    "NumberAllowlist",
    "OwnerNote",
    "Person",
    "PlaybookVersion",
    "Policy",
    "Report",
    "ResearchEnquiry",
    "ResearchPlan",
    "SendAttempt",
    "SendingAccount",
    "SendingDomain",
    "Sequence",
    "Suppression",
    "Thread",
    "User",
    "WhatsAppNumberCheck",
]

# PDPL lawful-basis record created with every new lead (flush hook; compliance/lawful_basis.py)
import paralax.db.hooks  # noqa: E402,F401
