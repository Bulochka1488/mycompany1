import aiosqlite
from datetime import datetime

DB_PATH = "bot_database.db"


async def init_db():
    """Инициализация базы данных"""
    async with aiosqlite.connect(DB_PATH) as db:
        # Таблица клиентов
        await db.execute("""
            CREATE TABLE IF NOT EXISTS clients (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                phone TEXT,
                registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Таблица исполнителей
        await db.execute("""
            CREATE TABLE IF NOT EXISTS workers (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                phone TEXT,
                specialty TEXT,
                description TEXT,
                price_min INTEGER,
                price_max INTEGER,
                rating REAL DEFAULT 0,
                reviews_count INTEGER DEFAULT 0,
                is_verified INTEGER DEFAULT 0,
                is_active INTEGER DEFAULT 1,
                registered_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Таблица заказов
        await db.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_id INTEGER,
                worker_id INTEGER,
                specialty TEXT,
                description TEXT,
                address TEXT,
                price INTEGER,
                commission INTEGER,
                status TEXT DEFAULT 'new',
                client_phone TEXT,
                chat_message_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP,
                FOREIGN KEY (client_id) REFERENCES clients(user_id),
                FOREIGN KEY (worker_id) REFERENCES workers(user_id)
            )
        """)

        # Таблица откликов исполнителей на заказы
        await db.execute("""
            CREATE TABLE IF NOT EXISTS bids (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER,
                worker_id INTEGER,
                proposed_price INTEGER,
                message TEXT,
                accepted_client_price INTEGER DEFAULT 0,
                status TEXT DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (order_id) REFERENCES orders(id),
                FOREIGN KEY (worker_id) REFERENCES workers(user_id)
            )
        """)

        # Таблица отзывов
        await db.execute("""
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER,
                client_id INTEGER,
                worker_id INTEGER,
                rating INTEGER,
                text TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (order_id) REFERENCES orders(id),
                FOREIGN KEY (worker_id) REFERENCES workers(user_id)
            )
        """)

        await db.commit()


# ===== КЛИЕНТЫ =====

async def add_client(user_id: int, username: str, full_name: str, phone: str = None):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO clients (user_id, username, full_name, phone) VALUES (?, ?, ?, ?)",
            (user_id, username, full_name, phone)
        )
        await db.commit()


async def get_client(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM clients WHERE user_id = ?", (user_id,)) as cursor:
            return await cursor.fetchone()


# ===== ИСПОЛНИТЕЛИ =====

async def add_worker(user_id: int, username: str, full_name: str, phone: str,
                      specialty: str, description: str, price_min: int, price_max: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """INSERT OR REPLACE INTO workers
               (user_id, username, full_name, phone, specialty, description, price_min, price_max)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, username, full_name, phone, specialty, description, price_min, price_max)
        )
        await db.commit()


async def get_worker(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM workers WHERE user_id = ?", (user_id,)) as cursor:
            return await cursor.fetchone()


async def get_workers_by_specialty(specialty: str):
    """Получить всех активных исполнителей по специальности"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM workers WHERE specialty = ? AND is_active = 1",
            (specialty,)
        ) as cursor:
            return await cursor.fetchall()


async def get_top_workers(specialty: str, limit: int = 5):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT * FROM workers WHERE specialty = ? AND is_active = 1 AND is_verified = 1
               ORDER BY rating DESC LIMIT ?""",
            (specialty, limit)
        ) as cursor:
            return await cursor.fetchall()


async def verify_worker(user_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE workers SET is_verified = 1 WHERE user_id = ?", (user_id,))
        await db.commit()


async def get_all_workers():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM workers WHERE is_active = 1") as cursor:
            return await cursor.fetchall()


# ===== ЗАКАЗЫ =====

async def create_order(client_id: int, specialty: str, description: str, address: str, price: int):
    commission = int(price * 0.30)
    async with aiosqlite.connect(DB_PATH) as db:
        cursor = await db.execute(
            """INSERT INTO orders (client_id, specialty, description, address, price, commission, status)
               VALUES (?, ?, ?, ?, ?, ?, 'new')""",
            (client_id, specialty, description, address, price, commission)
        )
        await db.commit()
        return cursor.lastrowid


async def assign_worker(order_id: int, worker_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE orders SET worker_id = ?, status = 'accepted' WHERE id = ?",
            (worker_id, order_id)
        )
        await db.commit()


async def complete_order(order_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE orders SET status = 'completed', completed_at = ? WHERE id = ?",
            (datetime.now().isoformat(), order_id)
        )
        await db.commit()


async def get_order(order_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)) as cursor:
            return await cursor.fetchone()


async def get_client_orders(client_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM orders WHERE client_id = ? ORDER BY created_at DESC",
            (client_id,)
        ) as cursor:
            return await cursor.fetchall()


async def get_worker_orders(worker_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM orders WHERE worker_id = ? ORDER BY created_at DESC",
            (worker_id,)
        ) as cursor:
            return await cursor.fetchall()


async def get_new_orders(specialty: str = None):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        if specialty:
            async with db.execute(
                "SELECT * FROM orders WHERE specialty = ? AND status = 'new' ORDER BY created_at DESC",
                (specialty,)
            ) as cursor:
                return await cursor.fetchall()
        else:
            async with db.execute(
                "SELECT * FROM orders WHERE status = 'new' ORDER BY created_at DESC"
            ) as cursor:
                return await cursor.fetchall()


async def get_total_commission():
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COALESCE(SUM(commission), 0) FROM orders WHERE status = 'completed'"
        ) as cursor:
            result = await cursor.fetchone()
            return result[0]


# ===== ОТКЛИКИ (BIDS) =====

async def add_bid(order_id: int, worker_id: int, proposed_price: int, message: str = "", accepted_client_price: int = 0):
    """Добавить отклик исполнителя на заказ"""
    async with aiosqlite.connect(DB_PATH) as db:
        # Проверяем, не откликался ли уже
        async with db.execute(
            "SELECT id FROM bids WHERE order_id = ? AND worker_id = ?",
            (order_id, worker_id)
        ) as cursor:
            existing = await cursor.fetchone()
            if existing:
                return None  # Уже откликался

        cursor = await db.execute(
            "INSERT INTO bids (order_id, worker_id, proposed_price, message, accepted_client_price, status) VALUES (?, ?, ?, ?, ?, 'pending')",
            (order_id, worker_id, proposed_price, message, accepted_client_price)
        )
        await db.commit()
        return cursor.lastrowid


async def get_bids_for_order(order_id: int):
    """Получить все отклики на заказ"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """SELECT b.*, w.full_name, w.rating, w.reviews_count, w.description, w.phone
               FROM bids b
               JOIN workers w ON b.worker_id = w.user_id
               WHERE b.order_id = ? AND b.status = 'pending'
               ORDER BY b.proposed_price ASC""",
            (order_id,)
        ) as cursor:
            return await cursor.fetchall()


async def get_bid_count_for_order(order_id: int):
    """Получить количество откликов на заказ"""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM bids WHERE order_id = ? AND status = 'pending'",
            (order_id,)
        ) as cursor:
            result = await cursor.fetchone()
            return result[0]


async def has_worker_bid(order_id: int, worker_id: int):
    """Проверить, откликался ли исполнитель на заказ"""
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT id FROM bids WHERE order_id = ? AND worker_id = ?",
            (order_id, worker_id)
        ) as cursor:
            result = await cursor.fetchone()
            return result is not None


async def accept_bid(bid_id: int):
    """Принять отклик — выбрать исполнителя"""
    async with aiosqlite.connect(DB_PATH) as db:
        # Получаем данные отклика
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM bids WHERE id = ?", (bid_id,)
        ) as cursor:
            bid = await cursor.fetchone()

        if not bid:
            return None

        # Обновляем статус отклика
        await db.execute(
            "UPDATE bids SET status = 'accepted' WHERE id = ?", (bid_id,)
        )

        # Обновляем заказ — назначаем исполнителя
        await db.execute(
            "UPDATE orders SET worker_id = ?, status = 'accepted' WHERE id = ?",
            (bid["worker_id"], bid["order_id"])
        )

        # Отклоняем остальные отклики
        await db.execute(
            "UPDATE bids SET status = 'rejected' WHERE order_id = ? AND id != ?",
            (bid["order_id"], bid_id)
        )

        await db.commit()
        return bid


async def reject_bid(order_id: int):
    """Отказаться от выбранного мастера — сбросить заказ"""
    async with aiosqlite.connect(DB_PATH) as db:
        # Сбрасываем статус заказа
        await db.execute(
            "UPDATE orders SET worker_id = NULL, status = 'new' WHERE id = ?",
            (order_id,)
        )

        # Все отклики снова активны
        await db.execute(
            "UPDATE bids SET status = 'pending' WHERE order_id = ?",
            (order_id,)
        )

        await db.commit()


async def update_client_phone(order_id: int, phone: str):
    """Обновить номер телефона клиента в заказе"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE orders SET client_phone = ? WHERE id = ?",
            (phone, order_id)
        )
        await db.commit()


async def update_chat_message_id(order_id: int, message_id: int):
    """Сохранить ID сообщения заказа в чате"""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE orders SET chat_message_id = ? WHERE id = ?",
            (message_id, order_id)
        )
        await db.commit()


async def get_order_with_chat_message(order_id: int):
    """Получить заказ с ID сообщения в чате"""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM orders WHERE id = ?", (order_id,)
        ) as cursor:
            return await cursor.fetchone()


# ===== ОТЗЫВЫ =====

async def add_review(order_id: int, client_id: int, worker_id: int, rating: int, text: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO reviews (order_id, client_id, worker_id, rating, text) VALUES (?, ?, ?, ?, ?)",
            (order_id, client_id, worker_id, rating, text)
        )
        # Обновляем средний рейтинг исполнителя
        await db.execute(
            """UPDATE workers SET
               rating = (SELECT AVG(rating) FROM reviews WHERE worker_id = ?),
               reviews_count = (SELECT COUNT(*) FROM reviews WHERE worker_id = ?)
               WHERE user_id = ?""",
            (worker_id, worker_id, worker_id)
        )
        await db.commit()


async def get_worker_reviews(worker_id: int, limit: int = 5):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM reviews WHERE worker_id = ? ORDER BY created_at DESC LIMIT ?",
            (worker_id, limit)
        ) as cursor:
            return await cursor.fetchall()
