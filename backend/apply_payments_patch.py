import asyncio
import os
import sys
from dotenv import load_dotenv

# Ensure backend root is on path and load .env
backend_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, backend_dir)
load_dotenv(os.path.join(backend_dir, ".env"))

from database import async_session_factory
from infrastructure.database_patcher import apply_schema_patches

async def main():
    print("Connecting to database and applying schema patches...")
    async with async_session_factory() as session:
        await apply_schema_patches(session)
    print("Schema patch execution completed successfully!")

if __name__ == "__main__":
    asyncio.run(main())
