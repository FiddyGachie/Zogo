from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class VerificationResult:
    rule_id: str
    result: str
    reason: str = ""


def notice_digest_matches(stored_body: str, approved_body_sha256: str) -> VerificationResult:
    actual = hashlib.sha256(stored_body.encode("utf-8")).hexdigest()
    if actual != approved_body_sha256:
        return VerificationResult("notice_digest_matches", "failed", "digest_mismatch")
    return VerificationResult("notice_digest_matches", "passed", "")
