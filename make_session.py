import asyncio
from pyrogram import Client
import config

async def main():
    async with Client(":memory:", api_id=config.API_ID,
                      api_hash=config.API_HASH, in_memory=True) as c:
        print("\nSESSION_STRING:\n" + await c.export_session_string() + "\n")

asyncio.run(main())
