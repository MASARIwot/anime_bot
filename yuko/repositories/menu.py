from __future__ import annotations

from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yuko.domain.menu import MenuItem
from yuko.repositories._session import SessionOwner


class MenuRepository(Protocol):
    async def list_all(self) -> list[MenuItem]: ...

    async def list_section(self, section: str) -> list[MenuItem]: ...

    async def find_by_name(self, name: str) -> list[MenuItem]: ...

    async def get(self, section: str, name: str) -> MenuItem | None: ...

    async def upsert(self, *, section: str, name: str, price: str, description: str) -> MenuItem: ...

    async def update_price(self, section: str, name: str, price: str) -> MenuItem | None: ...

    async def delete(self, section: str, name: str) -> bool: ...


def _item(row: object) -> MenuItem:
    data = row._mapping  # type: ignore[attr-defined]
    return MenuItem(
        section=data["section"],
        name=data["name"],
        price=data["price"],
        description=data["description"],
        updated_at=data["updated_at"],
    )


class PostgresMenuRepository(SessionOwner):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        session: AsyncSession | None = None,
    ) -> None:
        super().__init__(session_factory, session)

    async def list_all(self) -> list[MenuItem]:
        async with self.session_scope() as session:
            rows = (await session.execute(text("SELECT * FROM menu_items ORDER BY section, name"))).all()
            return [_item(row) for row in rows]

    async def list_section(self, section: str) -> list[MenuItem]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT * FROM menu_items WHERE section = :section ORDER BY name"),
                    {"section": section},
                )
            ).all()
            return [_item(row) for row in rows]

    async def find_by_name(self, name: str) -> list[MenuItem]:
        async with self.session_scope() as session:
            rows = (
                await session.execute(
                    text("SELECT * FROM menu_items WHERE lower(name) = lower(:name) ORDER BY section, name"),
                    {"name": name},
                )
            ).all()
            return [_item(row) for row in rows]

    async def get(self, section: str, name: str) -> MenuItem | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        SELECT * FROM menu_items
                        WHERE section = :section AND lower(name) = lower(:name)
                        """
                    ),
                    {"section": section, "name": name},
                )
            ).first()
            return _item(row) if row else None

    async def upsert(self, *, section: str, name: str, price: str, description: str) -> MenuItem:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO menu_items (section, name, price, description, updated_at)
                        VALUES (:section, :name, :price, :description, now())
                        ON CONFLICT (section, name) DO UPDATE SET
                            price = EXCLUDED.price,
                            description = EXCLUDED.description,
                            updated_at = now()
                        RETURNING *
                        """
                    ),
                    {"section": section, "name": name, "price": price, "description": description},
                )
            ).one()
            return _item(row)

    async def update_price(self, section: str, name: str, price: str) -> MenuItem | None:
        async with self.session_scope() as session:
            row = (
                await session.execute(
                    text(
                        """
                        UPDATE menu_items SET price = :price, updated_at = now()
                        WHERE section = :section AND lower(name) = lower(:name)
                        RETURNING *
                        """
                    ),
                    {"section": section, "name": name, "price": price},
                )
            ).first()
            return _item(row) if row else None

    async def delete(self, section: str, name: str) -> bool:
        async with self.session_scope() as session:
            result = await session.execute(
                text("DELETE FROM menu_items WHERE section = :section AND lower(name) = lower(:name)"),
                {"section": section, "name": name},
            )
            return bool(result.rowcount)
