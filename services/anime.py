import aiohttp

JIKAN_BASE = "https://api.jikan.moe/v4"


async def get_currently_airing(limit: int = 5) -> list[dict]:
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{JIKAN_BASE}/seasons/now?limit={limit}") as r:
            data = await r.json()
            return [
                {
                    "title": a["title"],
                    "score": a.get("score", "N/A"),
                    "synopsis": (a.get("synopsis") or "")[:120] + "...",
                }
                for a in data.get("data", [])[:limit]
            ]


async def search_anime(query: str) -> dict | None:
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{JIKAN_BASE}/anime?q={query}&limit=1") as r:
            data = await r.json()
            results = data.get("data", [])
            if not results:
                return None
            a = results[0]
            images = a.get("images", {})
            image_url = (
                images.get("jpg", {}).get("large_image_url")
                or images.get("jpg", {}).get("image_url")
            )
            return {
                "title": a["title"],
                "score": a.get("score", "N/A"),
                "status": a.get("status", ""),
                "synopsis": (a.get("synopsis") or "")[:200] + "...",
                "url": a.get("url", ""),
                "image_url": image_url,
            }


def format_airing(shows: list[dict]) -> str:
    lines = ["*Currently Airing* 📺\n"]
    for s in shows:
        lines.append(f"*{s['title']}* — ⭐ {s['score']}\n_{s['synopsis']}_\n")
    return "\n".join(lines)
