from fastapi import FastAPI
from contextlib import asynccontextmanager

from src.data.database import pool
from src.routes import userRoutes
from src.routes import organizationRoutes
from src.routes import projectRoutes
from src.routes import TeamRoutes
from src.routes import taskRoutes
from src.routes import commentRoutes
from src.routes import activityRoutes

@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open(wait=True)

    yield

    pool.close()


app = FastAPI(lifespan=lifespan)

app.include_router(userRoutes.router)
app.include_router(organizationRoutes.router)
app.include_router(TeamRoutes.router)
app.include_router(projectRoutes.router)
app.include_router(taskRoutes.router)
app.include_router(commentRoutes.router)
app.include_router(activityRoutes.router)