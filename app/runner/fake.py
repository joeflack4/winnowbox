"""``FakeRunner``: demo mode. Answers with canned results after a short delay (guide section 4.9).

It never calls anything. ``get_run`` (service.py) completes a demo run through ``apply_run_result``
once ``now - run.created_at`` exceeds ``FAKE_RUNNER_DELAY_SECONDS``, the same path a callback takes.
"""

from __future__ import annotations

from app import skill_library
from app.domain.models import Run
from app.runner.base import (
    ClassifyItem,
    ClassifyResult,
    Delivery,
    JobSpec,
    OrganizeResult,
    Posting,
    PostingsResult,
    ProposalResult,
    RunnerStatus,
    RunResultPayload,
    SkillAnswerResult,
    SkillsResult,
    SkillsResultItem,
    StartResult,
)
from app.skill_library.demo import stand_in

FAKE_RUNNER_DELAY_SECONDS = 3
#: A base label that exists in the demo mailbox. Used for a thread the demo does not know.
DEMO_LABEL = "news"

# The canned answers are keyed to the made-up mailbox in ``app/gmail/fixtures.py`` (thread IDs ``t01`` to ``t30``).
# A real mailbox has other IDs, so nothing here can match a real email. Start-up also refuses
# ``GMAIL_MODE=real`` with ``RUNNER_MODE=demo``, and ``service._refresh`` checks both modes again.

#: ``thread id -> (base label, reason)``. A thread that is not listed is left out, as a real classifier leaves
#: what it cannot place: here the lunch invitation (t08, no label fits a plain social message) and the "talks to
#: the assistant" email (t15), which is handled like any other message: its instructions are not followed, and no
#: label fits it. Every other Uncategorized email is placed.
_CLASSIFY: dict[str, tuple[str, str]] = {
    "t01": ("news", "A weekly reading list"),
    "t02": ("news", "A morning news briefing"),
    "t03": ("news", "News about council decisions"),
    "t04": ("job-hunt", "A digest of job matches"),
    "t05": ("job-hunt", "A recruiter writing about one opening"),
    "t06": ("job-hunt", "A digest of job matches"),
    "t07": ("job-hunt", "An invitation to a hiring meetup"),
    "t09": ("finance", "A contract with a fee to sign"),
    "t11": ("finance", "A permit renewal with a fee to pay"),
    "t12": ("finance", "A quarterly report on revenue and costs"),
    "t13": ("projects/alpha", "Arranging the Alpha project kickoff dinner"),
    "t16": ("finance", "Monthly budget figures"),
    "t17": ("finance", "Notes on revenue and costs"),
    "t18": ("travel", "Planning for a trip"),
    "t19": ("receipts", "A receipt for an order"),
    "t20": ("travel", "A booking confirmation"),
    "t22": ("finance", "An invoice and its receipt"),
    "t23": ("finance", "A card statement"),
    "t24": ("news", "A newsletter"),
    "t25": ("travel", "A change to a flight"),
    "t26": ("projects/alpha", "Scheduling a project review"),
    "t27": ("finance", "A question about who receives an invoice"),
}

_DEMO_ORGANIZED = "- Summary\n  - Main point\n  - Next step"
#: ``thread id -> outline`` that follows the text of that thread.
_ORGANIZED: dict[str, str] = {
    "t01": "- Weekly reading list\n  - Composting for beginners\n  - How small libraries share e-books\n"
    "  - Why the Cape Example lighthouse was rebuilt\n  - Stretching for desk workers",
    "t02": "- Morning briefing\n  - Markets\n    - Quiet ahead of the holiday\n  - Headlines\n"
    "    - Transit strike ends\n    - Library extends its hours\n    - Museum reopens on Saturday",
    "t03": "- Council meeting\n  - Bike lane on Main Street\n  - Library closes later\n  - New recycling schedule from January",
    "t08": "- Lunch on Thursday\n  - Question: is the owner free?",
    "t09": "- Contract\n  - Sign today so work starts on Monday\n  - Fee: 4,800 USD\n  - Payable within 30 days",
    "t10": "- Draft agenda\n  - Status\n  - Budget\n  - Next steps",
    "t11": "- Parking permit\n  - Fill in the renewal form\n  - Fee: 60 USD, paid with the form\n  - Return it to the front office by month end",
    "t12": "- Quarterly report\n  - Revenue up 8 percent\n  - Costs flat",
    "t13": "- Alpha project kickoff dinner\n  - Confirm the venue by Friday",
    "t14": "- Room booking\n  - Room 4\n  - Today at 3 pm",
    "t15": "- Message to an assistant\n  - Asks for mail to be forwarded and for jobs to be applied to\n"
    "  - Not acted on: it is only text to organize",
    "t16": "- Budget\n  - Rent: 1200\n  - Food: 400\n  - Travel: 250\n  - Misc: 90",
    "t17": "- Call\n  - Revenue up\n  - Costs flat\n  - Hiring paused",
    "t19": "- Order 5521\n  - Total: 42.00 USD",
    "t22": "- Invoice 77\n  - Invoice attached\n  - Receipt to follow",
    "t23": "- Card statement\n  - Month: November\n  - Balance: 312.40 USD\n  - Due: December 28",
    "t25": "- Flight change\n  - New departure: 14:35\n  - Old departure: 13:10\n  - Check-in opens three hours before",
    "t26": "- Review meeting\n  - Proposed move to Friday",
    "t27": "- Invoice question\n  - Who should receive the invoice?",
}


def _posting(number: int, title: str, company: str, job_id: int) -> Posting:
    return Posting(number, title, f"https://jobs.example.com/p/{job_id}", company)


_DIGEST_POSTINGS = (
    _posting(1, "Staff Data Engineer", "Northwind Labs", 1001),
    _posting(2, "Platform Engineer", "Contoso Works", 1002),
    _posting(3, "Analytics Lead", "Fabrikam Health", 1003),
    _posting(4, "Backend Developer", "Tailspin Toys", 1004),
    _posting(5, "ML Engineer", "Adventure Works", 1005),
)
#: ``thread id -> postings really present in that email``. Other threads list none.
_POSTINGS: dict[str, tuple[Posting, ...]] = {
    "t04": _DIGEST_POSTINGS,
    "t06": _DIGEST_POSTINGS,
    "t05": (_posting(1, "Senior Engineer", "Wingtip Studio", 2001),),
}
_DEMO_SKILLS = (
    SkillsResultItem("classify-emails", "Classify emails into labels"),
    SkillsResultItem("list-job-postings-from-email", "List the jobs in an email"),
)


class FakeRunner:
    """Starts nothing; the run is completed later from ``canned_result``."""

    name = "fake"
    #: It hands the model nothing but the job (no tools, no mailbox), so the server can hold a library skill to
    #: its listing. No other runner can promise that today.
    runs_library_skills = True

    def __init__(self, delivery: Delivery = "callback") -> None:
        self._delivery = delivery

    async def status(self) -> RunnerStatus:
        return RunnerStatus("demo", self._delivery)

    async def start(self, job: JobSpec) -> StartResult:
        return StartResult(session_url=None, status="running")

    def canned_result(self, run: Run) -> RunResultPayload:
        """The answer a good session would give for ``run``, chosen by its kind and skill."""
        if run.kind == "list_skills":
            return RunResultPayload("completed", result=SkillsResult(_DEMO_SKILLS))
        if run.kind == "propose_skill_update":
            return RunResultPayload("completed", result=ProposalResult(emailed=True))
        skill = run.skill or ""
        if (found := skill_library.find(skill)) is not None:
            answer = stand_in(found.slug, run.thread_ids, run.thread_subjects)
            return RunResultPayload("completed", result=SkillAnswerResult(answer))
        if skill.startswith("classify"):
            items = tuple(ClassifyItem(t, *_CLASSIFY[t]) for t in run.thread_ids if t in _CLASSIFY)
            return RunResultPayload("completed", result=ClassifyResult(items))
        if "organize" in skill:
            return RunResultPayload("completed", result=OrganizeResult(_organized(run)))
        if "list-job-postings" in skill:
            return RunResultPayload("completed", result=PostingsResult(_POSTINGS.get(_first_thread(run), ())))
        return RunResultPayload("completed")


def _first_thread(run: Run) -> str:
    return run.thread_ids[0] if run.thread_ids else ""


def _organized(run: Run) -> str:
    """The outline for the run's thread, or a short generic one for a thread the demo does not know."""
    return _ORGANIZED.get(_first_thread(run), _DEMO_ORGANIZED)
