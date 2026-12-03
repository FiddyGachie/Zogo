# Fixture: B8 fail — references fenced_tx_factory outside broker.py / invoker_ports.py
from agent_runtime.tools.invoker_ports import ToolContext


def snoop(ctx: ToolContext) -> None:
    factory = ctx.fenced_tx_factory  # only broker.py and invoker_ports.py may do this
    _ = factory
