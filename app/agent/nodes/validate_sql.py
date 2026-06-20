from langgraph.runtime import Runtime

from app.agent.context import DataAgentContext
from app.agent.state import DataAgentState
from app.core.log import logger


async def validate_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    writer = runtime.stream_writer
    writer({"type": "progress", "step": "验证SQL", "status": "running"})

    try:
        dw_mysql_repository = runtime.context["dw_mysql_repository"]

        sql = state["sql"]

        try:
            await dw_mysql_repository.validate_sql(sql)
            writer({"type": "progress", "step": "验证SQL", "status": "success"})
            logger.info(f"SQL验证成功: {sql}")
            return {"error": None}
        except Exception as e:
            writer({"type": "progress", "step": "验证SQL", "status": "success"})
            logger.error(f"SQL验证失败: {sql}")
            return {"error": str(e)}
    except Exception as e:
        logger.error(f"验证sql失败:{e}")
        writer({"type": "progress", "step": "验证SQL", "status": "error"})
        raise
    
