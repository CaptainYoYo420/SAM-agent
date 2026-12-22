import httpx
import asyncio

async def main():
    async with httpx.AsyncClient() as client:
        resp = await client.get('https://gibplpolicysup.freshdesk.com/api/v2/tickets/7650652', auth=('P1Bel4S5YunsZkuu0gA', 'X'))
        print(f"Status: {resp.status_code}")
        print(resp.json())

asyncio.run(main())
