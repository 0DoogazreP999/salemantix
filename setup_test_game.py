import asyncio

from database import db_connect, init_db

async def setup_test_game():
    await init_db()

    async with db_connect() as db:
        # Clean up
        await db.execute('DELETE FROM plays')
        await db.execute('DELETE FROM event_players')
        await db.execute('DELETE FROM cards')
        await db.execute('DELETE FROM events')
        await db.execute('DELETE FROM users')
        await db.commit()
        
        event_name = 'Alpha Test'
        await db.execute('INSERT INTO events (guild_id, name, status) VALUES (?, ?, ?)', (0, event_name, 'setup'))
        cursor = await db.execute('SELECT id FROM events WHERE name = ?', (event_name,))
        event_id = (await cursor.fetchone())[0]
        
        categories = ['Prospecting', 'Discovery', 'Objections', 'Closing', 'Follow-Up']
        values = [100, 200, 300, 400, 500]
        task_templates = {
            'Prospecting': 'Find a qualified business lead and write the first outreach message.',
            'Discovery': 'Ask three discovery questions that uncover the buyer pain and budget.',
            'Objections': 'Handle a price, timing, or trust objection with a clear response.',
            'Closing': 'Make a confident close and ask for the next committed step.',
            'Follow-Up': 'Write a follow-up that summarizes value and keeps the deal moving.',
        }
        
        for cat in categories:
            for val in values:
                task = f'{val} point sales challenge: {task_templates[cat]}'
                await db.execute(
                    'INSERT INTO cards (event_id, category, value, task) VALUES (?, ?, ?, ?)',
                    (event_id, cat, val, task)
                )
        
        await db.commit()
        print(f'Created event "{event_name}" with {len(categories) * len(values)} cards.')

if __name__ == '__main__':
    asyncio.run(setup_test_game())
