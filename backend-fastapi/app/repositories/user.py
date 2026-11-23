from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


class UserRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _one(self, *conditions) -> User | None:
        result = await self.db.execute(select(User).where(*conditions))
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> User | None:
        return await self._one(User.email == email)

    async def get_by_google_id(self, google_id: str) -> User | None:
        return await self._one(User.google_id == google_id)

    async def get_by_refresh_hash(self, token_hash: str) -> User | None:
        return await self._one(User.refresh_token == token_hash)

    async def get_by_reset_hash(self, token_hash: str) -> User | None:
        return await self._one(User.reset_token == token_hash)

    async def add(self, user: User) -> User:
        """Insere e faz flush; levanta IntegrityError se e-mail/google_id já existir."""
        self.db.add(user)
        await self.db.flush()
        return user
