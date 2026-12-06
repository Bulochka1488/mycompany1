"""
Скрипт для добавления тестовых исполнителей в базу данных.
Запустите: python add_test_workers.py
"""
import asyncio
import sqlite3

DB_PATH = "bot_database.db"


async def add_test_workers():
    """Добавляет тестовых исполнителей"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Тестовые исполнители
    workers = [
        {
            "user_id": 100001,
            "username": "master_ivan",
            "full_name": "Иван Петров",
            "phone": "+7 (999) 123-45-67",
            "specialty": "Сантехник",
            "description": "Опыт 10 лет. Ремонт кранов, унитазов, замена труб. Работаю быстро и качественно.",
            "price_min": 1500,
            "price_max": 5000,
            "rating": 4.8,
            "reviews_count": 23,
            "is_verified": 1,
            "is_active": 1,
        },
        {
            "user_id": 100002,
            "username": "welder_sergey",
            "full_name": "Сергей Сидоров",
            "phone": "+7 (999) 234-56-78",
            "specialty": "Сварщик",
            "description": "Аргонная и электросварка. Ворота, заборы, конструкции. Выезд по городу.",
            "price_min": 2000,
            "price_max": 15000,
            "rating": 4.5,
            "reviews_count": 15,
            "is_verified": 1,
            "is_active": 1,
        },
        {
            "user_id": 100003,
            "username": "cleaner_anna",
            "full_name": "Анна Козлова",
            "phone": "+7 (999) 345-67-89",
            "specialty": "Клинер",
            "description": "Генеральная и поддерживающая уборка. Квартиры, офисы. Свои средства и инвентарь.",
            "price_min": 2000,
            "price_max": 8000,
            "rating": 4.9,
            "reviews_count": 42,
            "is_verified": 1,
            "is_active": 1,
        },
        {
            "user_id": 100004,
            "username": "electric_dmitry",
            "full_name": "Дмитрий Волков",
            "phone": "+7 (999) 456-78-90",
            "specialty": "Электрик",
            "description": "Электромонтаж, замена проводки, установка розеток и светильников. Допуск до 1000В.",
            "price_min": 1000,
            "price_max": 10000,
            "rating": 4.7,
            "reviews_count": 31,
            "is_verified": 1,
            "is_active": 1,
        },
        {
            "user_id": 100005,
            "username": "plumber_alex",
            "full_name": "Алексей Морозов",
            "phone": "+7 (999) 567-89-01",
            "specialty": "Сантехник",
            "description": "Установка сантехники, устранение засоров, замена смесителей. Работаю без выходных.",
            "price_min": 1000,
            "price_max": 7000,
            "rating": 4.6,
            "reviews_count": 18,
            "is_verified": 1,
            "is_active": 1,
        },
        {
            "user_id": 100006,
            "username": "cleaner_maria",
            "full_name": "Мария Новикова",
            "phone": "+7 (999) 678-90-12",
            "specialty": "Клинер",
            "description": "Уборка после ремонта, мытьё окон, химчистка мебели. Эко-средства.",
            "price_min": 2500,
            "price_max": 12000,
            "rating": 4.4,
            "reviews_count": 9,
            "is_verified": 1,
            "is_active": 1,
        },
    ]

    for w in workers:
        cursor.execute(
            """INSERT OR REPLACE INTO workers
               (user_id, username, full_name, phone, specialty, description,
                price_min, price_max, rating, reviews_count, is_verified, is_active)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                w["user_id"], w["username"], w["full_name"], w["phone"],
                w["specialty"], w["description"], w["price_min"], w["price_max"],
                w["rating"], w["reviews_count"], w["is_verified"], w["is_active"]
            )
        )

    conn.commit()
    conn.close()
    print(f"✅ Добавлено {len(workers)} тестовых исполнителей!")
    print("\nСписок:")
    for w in workers:
        print(f"  👷 {w['full_name']} — {w['specialty']} (⭐ {w['rating']})")


if __name__ == "__main__":
    asyncio.run(add_test_workers())
