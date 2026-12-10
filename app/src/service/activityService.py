from src.data import task_activity_log_data as activityData


def recordTaskActivity(conn, task_id, actor_id, event_type, metadata=None):
    return activityData.createTaskActivityLog(
        conn=conn,
        task_id=task_id,
        actor_id=actor_id,
        event_type=event_type,
        metadata=metadata,
    )


def getTaskActivityHistory(task_id, limit=20, offset=0):
    limit = max(1, min(limit, 100))
    offset = max(0, offset)

    items = activityData.getTaskActivityLogs(task_id, limit, offset)

    total = activityData.countTaskActivityLogs(task_id)

    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }
