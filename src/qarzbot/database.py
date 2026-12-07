from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from qarzbot.models import Base


def make_session_factory(database_url: str) -> async_sessionmaker[AsyncSession]:
    engine = create_async_engine(database_url, pool_pre_ping=True)
    return async_sessionmaker(engine, expire_on_commit=False)


async def create_schema(session_factory: async_sessionmaker[AsyncSession]) -> None:
    async with session_factory() as session:
        async with session.begin():
            await session.run_sync(Base.metadata.create_all)

