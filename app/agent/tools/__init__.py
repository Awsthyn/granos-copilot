"""The agent's tools. Adding one here is the only way to give the model a new capability."""

from app.agent.tools.base import AnyTool
from app.agent.tools.data_tools import CAMPAIGN_STATS, GET_POSITION, GET_PRICES, SEARCH_NORMAS
from app.agent.tools.hedge import SIMULATE_HEDGE
from app.agent.tools.merma import CALC_MERMA

TOOLS: tuple[AnyTool, ...] = (
    GET_PRICES,
    GET_POSITION,
    CALC_MERMA,
    SIMULATE_HEDGE,
    SEARCH_NORMAS,
    CAMPAIGN_STATS,
)
TOOLS_BY_NAME: dict[str, AnyTool] = {tool.name: tool for tool in TOOLS}
