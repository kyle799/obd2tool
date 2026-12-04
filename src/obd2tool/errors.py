class Obd2ToolError(Exception):
    """Base class for errors this tool reports to the user."""


class WriteBlocked(Obd2ToolError):
    """A request that could change the vehicle or the adapter was refused (ADR-0002)."""


class LinkError(Obd2ToolError):
    """The adapter or the bus reported an error."""


class UnknownOutcome(LinkError):
    """A change was sent, then the link failed before its answer: whether it was carried out is unknown.
    It is never sent again automatically (ADR-0038)."""


class NotSupportedYet(Obd2ToolError):
    """Something this version deliberately doesn't handle yet."""


class PlanRejected(Obd2ToolError):
    """A plan, or its confirmation, failed a check (ADR-0007 section 3, ADR-0009)."""
