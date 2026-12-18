import os
import httpx

response = httpx.post(
    "http://127.0.0.1:8000/api/v1/admin/auth/login",
    json={"email": os.environ["ADMIN_EMAIL"], "password": os.environ["ADMIN_PASSWORD"]},
    timeout=15.0,
)
print(response.status_code, response.text)
