"""Public API of the Municipal Approvals domain for other domains.

Read only: other domains can get the local authority approval result, but
cannot change approvals or see this domain's internal logic.
"""
from .service import LocalAuthorityApprovalReadiness, get_approval_readiness

__all__ = ["LocalAuthorityApprovalReadiness", "get_approval_readiness"]
