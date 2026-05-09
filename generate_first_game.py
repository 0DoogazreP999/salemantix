import asyncio

from database import db_connect, init_db

async def main():
    await init_db()
    event_name = 'Business Sales Event 1'
    cards = [
        {
            'category': 'Plumbing',
            'value': 100,
            'task': 'Business: Joe\'s Plumbing\nTask: Call Joe and pitch website redesign.\nLead: Joe, (555) 010-0101, joe.plumbing@example.com'
        },
        {
            'category': 'Landscaping',
            'value': 200,
            'task': 'Business: Green Thumb Landscaping\nTask: Call Sarah and offer social media marketing.\nLead: Sarah, (555) 010-0102, sarah.landscaping@example.com'
        },
        {
            'category': 'Dentist',
            'value': 300,
            'task': 'Business: Smile Dental\nTask: Call Dr. Lee and sell appointment booking software.\nLead: Dr. Lee, (555) 010-0103, dr.lee@example.com'
        },
        {
            'category': 'Auto Repair',
            'value': 400,
            'task': 'Business: QuickFix Auto\nTask: Call Mike and pitch Google Ads management.\nLead: Mike, (555) 010-0104, mike.auto@example.com'
        },
        {
            'category': 'Salon',
            'value': 500,
            'task': 'Business: Bella Salon\nTask: Call Bella and offer Instagram growth service.\nLead: Bella, (555) 010-0105, bella.salon@example.com'
        },
    ]
    async with db_connect() as db:
        # Create event
        await db.execute('INSERT INTO events (guild_id, name) VALUES (?, ?)', (0, event_name))
        cursor = await db.execute('SELECT id FROM events WHERE name = ?', (event_name,))
        event_id = (await cursor.fetchone())[0]
        for card in cards:
            await db.execute(
                'INSERT INTO cards (event_id, category, value, task) VALUES (?, ?, ?, ?)',
                (event_id, card['category'], card['value'], card['task'])
            )
        await db.commit()
    print(f'Event "{event_name}" and cards created.')

if __name__ == '__main__':
    asyncio.run(main())
