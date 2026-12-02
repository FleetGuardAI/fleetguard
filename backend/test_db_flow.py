import asyncio
import asyncpg
import os
import sys
from uuid import uuid4

async def main():
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    company_id = int(os.environ.get("TEST_COMPANY_ID", "1"))

    await conn.execute(
        '''INSERT INTO drivers (name, phone_number, status, company_id) 
           VALUES ($1, $2, $3, $4)''',
        'Test Driver', '+919999999999', 'INACTIVE', company_id
    )

    row = await conn.fetchrow('SELECT id, status, verification_status FROM drivers WHERE phone_number = $1 AND company_id = $2', '+919999999999', company_id)
    driver_id = row['id']
    print(f'Driver Created. Status: {row["status"]}, Verification: {row["verification_status"]}')

    doc_id = str(uuid4())
    await conn.execute(
        '''INSERT INTO documents (id, target_id, target_type, company_id, category, verification_status, original_filename, mime_type, storage_path, status, created_at, updated_at) 
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, now(), now())''',
        doc_id, str(driver_id), 'DRIVER', company_id, 'license_front', 'PENDING', 'test.jpg', 'image/jpeg', f'company_{company_id}/docs/test.jpg', 'UPLOADED'
    )

    await conn.execute('DELETE FROM documents WHERE id = $1', doc_id)
    await conn.execute('DELETE FROM drivers WHERE id = $1', driver_id)
    await conn.close()

asyncio.run(main())
