from app.skills.contracts import capability
from app.tools.openai_search import validate_query
from app.tools.gateway import gateway, tool_data


@capability("job_search")
async def run(query):
    validate_query(query)
    return tool_data(await gateway.search_web(query))
