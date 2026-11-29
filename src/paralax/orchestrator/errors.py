"""Job failure taxonomy. The queue decides retry / fail / requeue from the exception class."""

from __future__ import annotations


class Retryable(Exception):
    """Transient problem (timeout, 5xx, rate limit). Retried with exponential backoff."""


class Permanent(Exception):
    """Will never succeed as-is (4xx, bad input, unknown job kind). The job fails; nothing else is touched."""


class ChannelProblem(Exception):
    """The sending channel/account is the problem, not the job.

    The job is requeued WITHOUT using up an attempt and the account (if known) is paused.
    """

    def __init__(self, reason: str = "", account_id: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.account_id = account_id

    def __str__(self) -> str:
        return f"{self.reason} (account={self.account_id})" if self.account_id else self.reason


class OutcomeUnknown(Exception):
    """A send was attempted but we cannot tell whether the provider accepted it (e.g. a read timeout).

    The outbox marks the attempt ``unknown``; it is reconciled against the provider and never resent blindly.
    """


class InstructionsChanged(BaseException):  # noqa: N818
    """The owner gave this agent a new instruction while the job ran (chat steering): the job goes back to the
    queue at once, without using up an attempt, and restarts under the new instruction.

    A ``BaseException`` on purpose (like ``KeyboardInterrupt``): agents catch ``Exception`` around page reads
    and AI calls to carry on after one failure; this one must stop the job, not be taken as a bad page."""
