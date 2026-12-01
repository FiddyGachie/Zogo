"""Fixed attack-path edge and assumption tables."""

from __future__ import annotations

ASSUMPTIONS = {
    "AS-01": "An external contributor can open a pull request or comment whose content reaches the workflow run.",  # noqa: E501
    "AS-02": "A secret referenced by a workflow grants write access to the system it belongs to.",
    "AS-03": "The exposed credential is valid and has not been revoked.",
    "AS-04": "The default permission of the workflow token for this repository is write.",
    "AS-05": "The workflow token permission allows modification of the repository content.",
}

EDGE_RULES = {
    "AP-01": ("may_execute_attacker_code", "exposure", "workflow", "inferred", ("AS-01",)),
    "AP-02": ("runs_as", "workflow", "identity", "observed", ()),
    "AP-03": ("references_secret", "workflow", "identity", "observed", ()),
    "AP-04": ("may_use_privilege_on", "identity", "repository", "inferred", ("AS-02", "AS-05")),
    "AP-05": ("discloses_credential", "exposure", "identity", "observed", ()),
    "AP-06": ("may_authenticate_to", "identity", "external_system", "inferred", ("AS-03",)),
}
