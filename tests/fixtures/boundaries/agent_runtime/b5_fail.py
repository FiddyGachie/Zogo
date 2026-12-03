# Fixture: B5 fail — agent-runtime module references mission-engine write symbols
from mission_core.repositories import ActionIntentRepository


def run_something(repo: ActionIntentRepository) -> None:
    create_action_intent()
    repo.insert_action_receipt()
