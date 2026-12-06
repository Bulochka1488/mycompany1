import asyncio
import logging
from aiogram import Bot, Dispatcher, Router, F
from aiogram.types import Message, CallbackQuery
from aiogram.filters import Command
from aiogram.filters.command import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)

from config import BOT_TOKEN, ADMIN_ID, COMMISSION_RATE, SPECIALTY_CHATS, LOG_CHANNEL_ID
from database import (
    init_db, add_client, get_client, add_worker, get_worker,
    get_workers_by_specialty, get_top_workers, create_order, assign_worker,
    complete_order, get_order, get_client_orders, get_worker_orders,
    get_new_orders, get_total_commission, add_review, get_worker_reviews,
    verify_worker, get_all_workers,
    add_bid, get_bids_for_order, get_bid_count_for_order,
    has_worker_bid, accept_bid, reject_bid, update_client_phone,
    update_chat_message_id, get_order_with_chat_message
)

# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Создание бота и диспетчера
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
router = Router()
dp.include_router(router)

# ===== СОСТОЯНИЯ FSM =====

class ClientStates(StatesGroup):
    waiting_for_specialty = State()
    waiting_for_description = State()
    waiting_for_address = State()
    waiting_for_price = State()
    waiting_for_confirmation = State()
    waiting_for_review_rating = State()
    waiting_for_review_text = State()
    waiting_for_phone = State()  # Клиент оставляет номер для мастера


class WorkerStates(StatesGroup):
    waiting_for_phone = State()
    waiting_for_specialty = State()
    waiting_for_description = State()
    waiting_for_price_min = State()
    waiting_for_price_max = State()
    waiting_for_bid_price = State()
    waiting_for_bid_message = State()


# ===== КЛАВИАТУРЫ =====

def main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📝 Создать заказ")],
            [KeyboardButton(text="📋 Мои заказы"), KeyboardButton(text="👷 Стать исполнителем")],
            [KeyboardButton(text="ℹ️ О сервисе")]
        ],
        resize_keyboard=True
    )


def specialty_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔧 Сантехник", callback_data="spec_plumber")],
        [InlineKeyboardButton(text="⚡ Сварщик", callback_data="spec_welder")],
        [InlineKeyboardButton(text="🧹 Клинер", callback_data="spec_cleaner")],
        [InlineKeyboardButton(text="🔌 Электрик", callback_data="spec_electrician")],
        [InlineKeyboardButton(text="🏠 Разное", callback_data="spec_other")],
    ])


def back_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Отмена")]],
        resize_keyboard=True
    )


def get_specialty_name(callback_data: str) -> str:
    specialty_map = {
        "spec_plumber": "Сантехник",
        "spec_welder": "Сварщик",
        "spec_cleaner": "Клинер",
        "spec_electrician": "Электрик",
        "spec_other": "Разное"
    }
    return specialty_map.get(callback_data, "Разное")


# ===== СТАРТ И ГЛАВНОЕ МЕНЮ =====

@router.message(Command("start", "start_bid"))
async def cmd_start(message: Message, state: FSMContext, command: CommandObject = None):
    await state.clear()

    await add_client(
        user_id=message.from_user.id,
        username=message.from_user.username or "",
        full_name=message.from_user.full_name
    )

    # Проверяем, есть ли аргументы в команде /start
    if command and command.args:
        logger.info(f"🔗 Deep link получен: /start {command.args}")

        if command.args.startswith("bid_"):
            # Это deep link для отклика на заказ
            try:
                order_id = int(command.args.split("_")[1])
                logger.info(f"📋 Обработка отклика на заказ #{order_id}")
                await handle_bid_deep_link(message, state, order_id)
                return
            except (ValueError, IndexError) as e:
                logger.error(f"❌ Ошибка парсинга deep link: {e}")

    await message.answer(
        f"👋 Привет, {message.from_user.full_name}!\n\n"
        f"Добро пожаловать в сервис заказа услуг!\n\n"
        f"📝 Создайте заказ — мастера сами откликнутся с ценами!\n"
        f"Вы выбираете лучшего по цене и рейтингу.\n\n"
        f"Выберите действие:",
        reply_markup=main_keyboard()
    )


async def handle_bid_deep_link(message: Message, state: FSMContext, order_id: int):
    """Обработка deep link для отклика на заказ"""
    logger.info(f"🔗 handle_bid_deep_link вызван для заказа #{order_id}, пользователь {message.from_user.id}")

    order = await get_order(order_id)

    if not order:
        logger.error(f"❌ Заказ #{order_id} не найден")
        await message.answer("❌ Заказ не найден", reply_markup=main_keyboard())
        return

    logger.info(f"✅ Заказ #{order_id} найден, клиент: {order['client_id']}")

    # Проверяем, не заказчик ли это
    if order["client_id"] == message.from_user.id:
        await message.answer(
            "⚠️ Вы не можете откликнуться на свой заказ!",
            reply_markup=main_keyboard()
        )
        return

    # Проверяем, не откликался ли уже
    if await has_worker_bid(order_id, message.from_user.id):
        await message.answer(
            "⚠️ Вы уже откликнулись на этот заказ!",
            reply_markup=main_keyboard()
        )
        return

    # Проверяем, зарегистрирован ли как исполнитель
    worker = await get_worker(message.from_user.id)
    if not worker:
        await message.answer(
            "⚠️ Сначала зарегистрируйтесь как исполнитель!\n"
            "Нажмите «👷 Стать исполнителем» в меню.",
            reply_markup=main_keyboard()
        )
        return

    logger.info(f"✅ Мастер {worker['full_name']} готов откликнуться на заказ #{order_id}")

    # Показываем информацию о заказе и просим ввести цену
    # Создаем inline клавиатуру с кнопкой "Согласиться на цену заказчика"
    accept_price_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"✅ Согласиться на цену заказчика ({order['price']}₽)", callback_data="accept_client_price_before")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_bid")]
    ])

    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📋 <b>Заказ #{order_id}</b>\n\n"
        f"🔧 <b>Услуга:</b> {order['specialty']}\n"
        f"📝 <b>Запрос клиента:</b> {order['description']}\n"
        f"📍 <b>Адрес:</b> {order['address']}\n"
        f"💰 <b>Бюджет клиента:</b> {order['price']}₽\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"💵 <b>Предложите свою цену за выполнение работы:</b>\n"
        f"<i>💡 Введите число в рублях, например: 3000</i>\n"
        f"<i>💡 Или согласитесь на цену заказчика</i>",
        parse_mode="HTML",
        reply_markup=accept_price_keyboard
    )

    # Сохраняем состояние
    await state.update_data(bid_order_id=order_id)
    await state.set_state(WorkerStates.waiting_for_bid_price)
    logger.info(f"✅ Состояние установлено: waiting_for_bid_price для заказа #{order_id}")


@router.message(Command("chatid"))
async def cmd_chatid(message: Message):
    """Узнать ID чата — для настройки чатов специальностей"""
    if message.chat.type in ["group", "supergroup"]:
        await message.answer(f"📋 ID этого чата: <code>{message.chat.id}</code>\n\nСкопируйте это число и вставьте в файл .env", parse_mode="HTML")
    else:
        await message.answer("Эту команду нужно вызывать в групповом чате!")


@router.message(F.text == "❌ Отмена")
async def cancel_action(message: Message, state: FSMContext):
    # Проверяем, не в состоянии ли мы создания заказа или отклика
    current_state = await state.get_state()

    # Если в состоянии отклика - не сбрасываем, пусть обработает свой хендлер
    if current_state in [
        str(WorkerStates.waiting_for_bid_price),
        str(WorkerStates.waiting_for_bid_message)
    ]:
        return

    await state.clear()
    await message.answer("Действие отменено.", reply_markup=main_keyboard())


@router.message(F.text == "ℹ️ О сервисе")
async def about_service(message: Message):
    await message.answer(
        "📋 <b>О нашем сервисе</b>\n\n"
        "Мы соединяем клиентов с проверенными мастерами!\n\n"
        "<b>Как это работает:</b>\n"
        "1️⃣ Вы описываете проблему\n"
        "2️⃣ Указываете бюджет\n"
        "3️⃣ Мастера откликаются и предлагают свою цену\n"
        "4️⃣ Вы выбираете лучшего по цене и рейтингу\n"
        "5️⃣ Получаете контакт мастера и связываетесь напрямую\n\n"
        "✅ Быстро, удобно, безопасно!",
        parse_mode="HTML"
    )


# ===== СОЗДАНИЕ ЗАКАЗА =====

@router.message(F.text == "📝 Создать заказ")
async def start_order(message: Message, state: FSMContext):
    logger.info(f"Начало создания заказа от {message.from_user.id}")
    await state.clear()
    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 <b>Создание заказа</b>\n\n"
        f"🔧 <b>Шаг 1/4:</b> Какой мастер вам нужен?\n\n"
        f"💡 <i>Выберите специализацию из списка ниже</i>",
        parse_mode="HTML",
        reply_markup=specialty_keyboard()
    )
    await state.set_state(ClientStates.waiting_for_specialty)
    logger.info(f"Состояние установлено: waiting_for_specialty")


# ВАЖНО: этот хендлер обрабатывает выбор специализации ПЕРВЫМ
@router.callback_query(ClientStates.waiting_for_specialty, F.data.startswith("spec_"))
async def order_specialty_selected(callback: CallbackQuery, state: FSMContext):
    logger.info(f"✅ order_specialty_selected сработал! Callback: {callback.data}")

    try:
        await callback.answer()
    except Exception as e:
        logger.error(f"Ошибка callback.answer(): {e}")

    specialty = get_specialty_name(callback.data)
    await state.update_data(specialty=specialty)

    try:
        await callback.message.edit_text(
            f"✅ <b>Выбран мастер:</b> {specialty}\n\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📝 <b>Шаг 2/4:</b> Кратко опишите вашу проблему:\n\n"
            f"<i>💡 Что случилось? Что нужно сделать?</i>",
            parse_mode="HTML",
            reply_markup=back_keyboard()
        )
    except Exception as e:
        logger.error(f"Ошибка edit_text: {e}")
        # Если edit_text не работает, отправляем новое сообщение
        await callback.message.answer(
            f"✅ Выбран мастер: <b>{specialty}</b>\n\n"
            f"Шаг 2/4: Кратко опишите вашу проблему:\n"
            f"<i>(Что случилось? Что нужно сделать?)</i>",
            parse_mode="HTML",
            reply_markup=back_keyboard()
        )

    await state.set_state(ClientStates.waiting_for_description)
    logger.info(f"Состояние установлено: waiting_for_description")


@router.message(ClientStates.waiting_for_description)
async def process_order_description(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return

    await state.update_data(description=message.text)

    # Inline-кнопки "Пропустить" и "Отмена"
    skip_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📍 Пропустить (без адреса)", callback_data="skip_address")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_order_address")]
    ])

    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📍 <b>Шаг 3/4:</b> Укажите адрес\n\n"
        f"💡 <i>Чтобы найти мастера поближе</i>\n"
        f"👇 <i>Или нажмите кнопку ниже чтобы пропустить</i>",
        parse_mode="HTML",
        reply_markup=skip_keyboard
    )
    await state.set_state(ClientStates.waiting_for_address)


@router.callback_query(ClientStates.waiting_for_address, F.data == "skip_address")
async def skip_address(callback: CallbackQuery, state: FSMContext):
    logger.info(f"✅ skip_address вызван! Callback: {callback.data}")
    await callback.answer()
    await state.update_data(address="Не указан")

    await callback.message.edit_text(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>Шаг 4/4:</b> Укажите ваш бюджет\n\n"
        f"💵 <i>Какую сумму вы готовы заплатить за услугу?</i>\n"
        f"💡 <i>Введите число в рублях, например: 3000</i>",
        parse_mode="HTML",
        reply_markup=back_keyboard()
    )
    await state.set_state(ClientStates.waiting_for_price)
    logger.info(f"✅ Состояние установлено: waiting_for_price")


@router.callback_query(ClientStates.waiting_for_address, F.data == "cancel_order_address")
async def cancel_order_address(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()
    await callback.message.edit_text(
        "❌ Создание заказа отменено.",
        reply_markup=main_keyboard()
    )


@router.message(ClientStates.waiting_for_address)
async def process_order_address(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return

    address = message.text
    await state.update_data(address=address)
    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>Шаг 4/4:</b> Укажите ваш бюджет\n\n"
        f"💵 <i>Какую сумму вы готовы заплатить за услугу?</i>\n"
        f"💡 <i>Введите число в рублях, например: 3000</i>",
        parse_mode="HTML",
        reply_markup=back_keyboard()
    )
    await state.set_state(ClientStates.waiting_for_price)


@router.message(ClientStates.waiting_for_price)
async def process_order_price(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return

    try:
        price = int(message.text)
        if price <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Введите сумму числом (например: 3000)")
        return

    await state.update_data(price=price)
    data = await state.get_data()

    # Показываем красивое превью заказа с подтверждением
    confirm_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да, отправить заказ", callback_data="confirm_order")],
        [InlineKeyboardButton(text="❌ Нет, отменить", callback_data="cancel_order")]
    ])

    await message.answer(
        f"📋 <b>Проверьте ваш заказ:</b>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👷 <b>Выбранный исполнитель:</b> {data['specialty']}\n"
        f"📝 <b>Описание проблемы:</b> {data['description']}\n"
        f"📍 <b>Адрес:</b> {data['address']}\n"
        f"💰 <b>Ваш бюджет:</b> {price}₽\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"Всё верно? Отправить заказ мастерам?",
        parse_mode="HTML",
        reply_markup=confirm_keyboard
    )
    await state.set_state(ClientStates.waiting_for_confirmation)


# Обработка подтверждения заказа
@router.callback_query(F.data == "confirm_order")
async def confirm_order(callback: CallbackQuery, state: FSMContext):
    await callback.answer()

    data = await state.get_data()

    # Создаём заказ
    order_id = await create_order(
        client_id=callback.from_user.id,
        specialty=data["specialty"],
        description=data["description"],
        address=data["address"],
        price=data["price"]
    )

    await state.clear()

    await callback.message.edit_text(
        f"✅ <b>Заказ #{order_id} создан!</b>\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👷 <b>Выбранный исполнитель:</b> {data['specialty']}\n"
        f"📝 <b>Описание проблемы:</b> {data['description']}\n"
        f"📍 <b>Адрес:</b> {data['address']}\n"
        f"💰 <b>Ваш бюджет:</b> {data['price']}₽\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🔍 <b>Мы уже ищем подходящего исполнителя!</b>\n\n"
        f"⏳ Отклики мастеров придут прямо сюда в ближайшее время.\n"
        f"Вы получите уведомление, когда мастера откликнутся.",
        parse_mode="HTML"
    )

    await callback.message.answer(
        "Выберите действие:",
        reply_markup=main_keyboard()
    )

    # Отправляем заказ в чат мастеров
    chat_id = SPECIALTY_CHATS.get(data["specialty"], 0)

    if chat_id and chat_id != 0:
        try:
            # Получаем username бота для deep link
            bot_info = await bot.get_me()
            bot_username = bot_info.username

            await bot.send_message(
                chat_id,
                f"🆕 <b>Новый заказ #{order_id}!</b>\n\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"👷 <b>Требуется:</b> {data['specialty']}\n"
                f"📝 <b>Проблема:</b> {data['description']}\n"
                f"📍 <b>Адрес:</b> {data['address']}\n"
                f"💰 <b>Бюджет клиента:</b> {data['price']}₽\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"Нажмите кнопку ниже, чтобы откликнуться:",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(
                        text="✅ Принять заказ и предложить цену",
                        url=f"https://t.me/{bot_username}?start=bid_{order_id}"
                    )]
                ])
            )
        except Exception as e:
            logger.error(f"Не удалось отправить в чат {chat_id}: {e}")
    else:
        # Чат не настроен — пишем админу
        try:
            await bot.send_message(
                ADMIN_ID,
                f"⚠️ Чат для специальности '{data['specialty']}' не настроен!\n"
                f"Заказ #{order_id} некуда отправить.\n\n"
                f"1. Добавьте бота в чат мастеров\n"
                f"2. В чате напишите /chatid\n"
                f"3. Впишите ID в файл .env (поле CHAT_PLUMBER и т.д.)",
            )
        except Exception:
            pass


@router.callback_query(F.data == "cancel_order")
async def cancel_order(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.clear()

    await callback.message.edit_text(
        "❌ Заказ отменён.\n\n"
        "Если передумаете — создайте заказ заново.",
    )

    await callback.message.answer(
        "Выберите действие:",
        reply_markup=main_keyboard()
    )

    # ===== ОТПРАВЛЯЕМ ЗАКАЗ В ЧАТ МАСТЕРОВ =====
    chat_id = SPECIALTY_CHATS.get(data["specialty"], 0)

    if chat_id and chat_id != 0:
        try:
            # Получаем username бота для deep link
            bot_info = await bot.get_me()
            bot_username = bot_info.username

            # Формируем красивое сообщение заказа
            order_text = (
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆕 <b>Новый заказ #{order_id}!</b>\n\n"
                f"🔧 <b>Требуется:</b> {data['specialty']}\n"
                f"📝 <b>Проблема:</b> {data['description']}\n"
                f"📍 <b>Адрес:</b> {data['address']}\n"
                f"💰 <b>Бюджет клиента:</b> {data['price']}₽\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"📊 <b>Откликов:</b> 0\n\n"
                f"Нажмите кнопку ниже, чтобы откликнуться:"
            )

            msg = await bot.send_message(
                chat_id,
                order_text,
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(
                        text="✅ Принять заказ и предложить цену",
                        url=f"https://t.me/{bot_username}?start=bid_{order_id}"
                    )]
                ])
            )

            # Сохраняем ID сообщения для последующего редактирования
            await update_chat_message_id(order_id, msg.message_id)
            logger.info(f"✅ Заказ #{order_id} отправлен в чат, message_id={msg.message_id}")

        except Exception as e:
            logger.error(f"Не удалось отправить в чат {chat_id}: {e}")
            try:
                await bot.send_message(
                    ADMIN_ID,
                    f"⚠️ Чат для '{data['specialty']}' не настроен!\n"
                    f"Заказ #{order_id} не отправлен в чат.\n"
                    f"Добавьте бота в чат и выполните /chatid",
                )
            except Exception:
                pass
    else:
        try:
            await bot.send_message(
                ADMIN_ID,
                f"⚠️ Чат для специальности '{data['specialty']}' не настроен!\n"
                f"Заказ #{order_id} некуда отправить.\n\n"
                f"1. Добавьте бота в чат мастеров\n"
                f"2. В чате напишите /chatid\n"
                f"3. Впишите ID в файл .env",
            )
        except Exception:
            pass

    # Уведомляем админа
    try:
        await bot.send_message(
            ADMIN_ID,
            f"🆕 <b>Новый заказ #{order_id}</b>\n\n"
            f"🔧 {data['specialty']}\n"
            f"📝 {data['description']}\n"
            f"📍 {data['address']}\n"
            f"💰 {data['price']}₽",
            parse_mode="HTML"
        )
    except Exception:
        pass


# ===== ОТКЛИКИ ИЗ ЧАТА =====

@router.callback_query(F.data.startswith("bid_accept_"))
async def bid_accept_from_chat(callback: CallbackQuery, state: FSMContext):
    """Мастер нажал 'Принять заказ' в чате — пишем ему в личку"""
    order_id = int(callback.data.split("_")[2])
    order = await get_order(order_id)

    if not order:
        await callback.answer("❌ Заказ не найден", show_alert=True)
        return

    # Проверяем, не заказчик ли это
    if order["client_id"] == callback.from_user.id:
        await callback.answer("⚠️ Вы не можете откликнуться на свой заказ!", show_alert=True)
        return

    # Проверяем, не откликался ли уже
    if await has_worker_bid(order_id, callback.from_user.id):
        await callback.answer("⚠️ Вы уже откликнулись на этот заказ!", show_alert=True)
        return

    # Проверяем, зарегистрирован ли как исполнитель
    worker = await get_worker(callback.from_user.id)
    if not worker:
        await callback.answer(
            "⚠️ Сначала зарегистрируйтесь как исполнитель в боте!",
            show_alert=True
        )
        return

    # Отвечаем на callback в чате (убираем "часики")
    await callback.answer("✅ Открываю личку с ботом...", show_alert=True)

    # Пишем мастеру в ЛИЧКУ
    try:
        # Создаем inline клавиатуру с кнопкой "Согласиться на цену заказчика"
        accept_price_keyboard = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"✅ Согласиться на цену заказчика ({order['price']}₽)", callback_data="accept_client_price_before")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel_bid")]
        ])

        await bot.send_message(
            callback.from_user.id,
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📋 <b>Заказ #{order_id}</b>\n\n"
            f"🔧 <b>Услуга:</b> {order['specialty']}\n"
            f"📝 <b>Запрос клиента:</b> {order['description']}\n"
            f"📍 <b>Адрес:</b> {order['address']}\n"
            f"💰 <b>Бюджет клиента:</b> {order['price']}₽\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"💵 <b>Предложите свою цену за выполнение работы:</b>\n"
            f"<i>💡 Введите число в рублях, например: 3000</i>\n"
            f"<i>💡 Или согласитесь на цену заказчика</i>",
            parse_mode="HTML",
            reply_markup=accept_price_keyboard
        )
    except Exception:
        await bot.send_message(
            callback.from_user.id,
            "⚠️ Сначала напишите боту /start, чтобы он мог писать вам в личку!"
        )
        return

    # Сохраняем состояние
    await state.update_data(bid_order_id=order_id)
    await state.set_state(WorkerStates.waiting_for_bid_price)


@router.callback_query(WorkerStates.waiting_for_bid_price, F.data == "accept_client_price_before")
async def accept_client_price_before(callback: CallbackQuery, state: FSMContext):
    """Обработка inline кнопки 'Согласиться на цену заказчика' ДО ввода цены"""
    await callback.answer()

    data = await state.get_data()
    order_id = data["bid_order_id"]
    order = await get_order(order_id)

    # Устанавливаем цену заказчика и флаг согласия
    await state.update_data(bid_price=order["price"])
    await state.update_data(accepted_client_price=1)

    # Inline кнопка "Пропустить комментарий"
    skip_comment_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭️ Пропустить комментарий", callback_data="skip_bid_comment")]
    ])

    await callback.message.edit_text(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>Вы согласились на цену заказчика!</b>\n\n"
        f"💵 <b>Цена:</b> {order['price']}₽\n\n"
        f"💬 <b>Добавьте комментарий к отклику?</b>\n\n"
        f"<i>💡 Например: 'Сделаю за 2 часа', 'Есть все инструменты'</i>\n\n"
        f"⚠️ <b>ВАЖНО:</b> Запрещено делиться контактами (телефон, Telegram) до того, как клиент вас выберет. Нарушение повлечёт блокировку аккаунта!",
        parse_mode="HTML",
        reply_markup=skip_comment_keyboard
    )
    await state.set_state(WorkerStates.waiting_for_bid_message)


@router.callback_query(WorkerStates.waiting_for_bid_price, F.data == "cancel_bid")
async def cancel_bid(callback: CallbackQuery, state: FSMContext):
    """Обработка inline кнопки 'Отмена'"""
    await callback.answer()
    await state.clear()
    await callback.message.edit_text(
        "❌ Отклик отменён.",
        reply_markup=main_keyboard()
    )


@router.message(WorkerStates.waiting_for_bid_price)
async def bid_price_input(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отклик отменён.", reply_markup=main_keyboard())
        return

    try:
        price = int(message.text)
        if price <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Введите цену числом (например: 3000)")
        return

    data = await state.get_data()
    order_id = data["bid_order_id"]
    order = await get_order(order_id)

    await state.update_data(bid_price=price)
    await state.update_data(accepted_client_price=0)  # По умолчанию не согласился

    logger.info(f"✅ bid_price_input: цена {price}₽ установлена, order_id={order_id}")

    # Inline кнопка "Пропустить комментарий"
    skip_comment_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭️ Пропустить комментарий", callback_data="skip_bid_comment")]
    ])

    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💵 <b>Ваша цена:</b> {price}₽\n\n"
        f"💬 <b>Добавьте комментарий к отклику?</b>\n\n"
        f"<i>💡 Например: 'Сделаю за 2 часа', 'Есть все инструменты'</i>\n\n"
        f"⚠️ <b>ВАЖНО:</b> Запрещено делиться контактами (телефон, Telegram) до того, как клиент вас выберет. Нарушение повлечёт блокировку аккаунта!",
        parse_mode="HTML",
        reply_markup=skip_comment_keyboard
    )

    await state.set_state(WorkerStates.waiting_for_bid_message)
    logger.info(f"✅ bid_price_input: состояние установлено в waiting_for_bid_message")


@router.callback_query(WorkerStates.waiting_for_bid_message, F.data == "skip_bid_comment")
async def skip_bid_comment(callback: CallbackQuery, state: FSMContext):
    """Обработка inline кнопки 'Пропустить комментарий'"""
    await callback.answer()

    data = await state.get_data()
    order_id = data["bid_order_id"]
    price = data["bid_price"]
    accepted_client_price = data.get("accepted_client_price", 0)

    # Если согласился на цену заказчика - используем цену заказчика
    if accepted_client_price:
        order = await get_order(order_id)
        price = order["price"]

    # Сохраняем отклик без комментария
    bid_id = await add_bid(
        order_id=order_id,
        worker_id=callback.from_user.id,
        proposed_price=price,
        message="",
        accepted_client_price=accepted_client_price
    )

    await state.clear()

    if bid_id is None:
        await callback.message.edit_text("⚠️ Вы уже откликнулись!")
        return

    worker = await get_worker(callback.from_user.id)

    await callback.message.edit_text(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>Отклик отправлен!</b>\n\n"
        f"📋 <b>Заказ:</b> #{order_id}\n"
        f"💵 <b>Ваша цена:</b> {price}₽\n"
        f"💬 <b>Комментарий:</b> Без комментария\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"⏳ <b>Клиент рассмотрит ваш отклик.</b>\n"
        f"<i>💡 Вы получите уведомление о решении клиента</i>",
        parse_mode="HTML"
    )

    await callback.message.answer("Выберите действие:", reply_markup=main_keyboard())

    # Уведомляем клиента и чат
    await notify_client_and_chat(callback.from_user.id, order_id, price, "", bid_id, worker)


@router.message(WorkerStates.waiting_for_bid_message)
async def bid_message_input(message: Message, state: FSMContext):
    logger.info(f"📝 bid_message_input вызван, текст: {message.text}")
    logger.info(f"📋 Текущее состояние: {await state.get_state()}")

    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отклик отменён.", reply_markup=main_keyboard())
        return

    bid_message = message.text
    data = await state.get_data()
    order_id = data["bid_order_id"]
    price = data["bid_price"]
    accepted_client_price = data.get("accepted_client_price", 0)

    # Если согласился на цену заказчика - используем цену заказчика
    if accepted_client_price:
        order = await get_order(order_id)
        price = order["price"]

    logger.info(f"📋 Данные отклика: order_id={order_id}, price={price}, message={bid_message}, accepted={accepted_client_price}")

    # Сохраняем отклик
    bid_id = await add_bid(
        order_id=order_id,
        worker_id=message.from_user.id,
        proposed_price=price,
        message=bid_message,
        accepted_client_price=accepted_client_price
    )

    logger.info(f"💾 Отклик сохранён, bid_id={bid_id}")

    await state.clear()

    if bid_id is None:
        await message.answer("⚠️ Вы уже откликнулись!", reply_markup=main_keyboard())
        return

    worker = await get_worker(message.from_user.id)

    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>Отклик отправлен!</b>\n\n"
        f"📋 <b>Заказ:</b> #{order_id}\n"
        f"💵 <b>Ваша цена:</b> {price}₽\n"
        f"💬 <b>Комментарий:</b> {bid_message}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"⏳ <b>Клиент рассмотрит ваш отклик.</b>\n"
        f"<i>💡 Вы получите уведомление о решении клиента</i>",
        parse_mode="HTML",
        reply_markup=main_keyboard()
    )

    # Уведомляем клиента и чат
    await notify_client_and_chat(message.from_user.id, order_id, price, bid_message, bid_id, worker)


async def send_log(order_id: int, status: str = "completed"):
    """Отправляет лог в канал логов"""
    logger.info(f"📊 send_log вызван: order_id={order_id}, status={status}, LOG_CHANNEL_ID={LOG_CHANNEL_ID}")

    if not LOG_CHANNEL_ID or LOG_CHANNEL_ID == 0:
        logger.warning(f"⚠️ LOG_CHANNEL_ID не установлен! Логи не будут отправляться.")
        return

    order = await get_order(order_id)
    if not order:
        logger.error(f"❌ Заказ #{order_id} не найден для логирования")
        return

    client = await get_client(order["client_id"])
    worker = await get_worker(order["worker_id"]) if order["worker_id"] else None

    # Получаем username клиента
    client_username = client["username"] if client else "unknown"
    client_link = f"<a href='tg://user?id={order['client_id']}'>{client['full_name'] if client else 'Неизвестно'}</a>"

    if status == "completed" and worker:
        # Полный лог - заказ завершён
        worker_username = worker["username"] if worker else "unknown"
        worker_link = f"<a href='tg://user?id={order['worker_id']}'>{worker['full_name']}</a>"

        # Получаем цену исполнителя из bids
        bids = await get_bids_for_order(order_id)
        worker_price = bids[0]["proposed_price"] if bids else order["price"]

        log_text = (
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ <b>ЗАКАЗ ВЫПОЛНЕН #{order_id}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📋 <b>Детали заказа:</b>\n"
            f"🔧 <b>Услуга:</b> {order['specialty']}\n"
            f"📝 <b>Проблема:</b> {order['description']}\n"
            f"📍 <b>Адрес:</b> {order['address']}\n\n"
            f"💰 <b>Финансы:</b>\n"
            f"💵 <b>Бюджет клиента:</b> {order['price']}₽\n"
            f"💵 <b>Цена исполнителя:</b> {worker_price}₽\n"
            f"💰 <b>Комиссия сервиса:</b> {int(worker_price * COMMISSION_RATE)}₽\n\n"
            f"👥 <b>Участники:</b>\n"
            f"👤 <b>Заказчик:</b> {client_link}\n"
            f"👷 <b>Исполнитель:</b> {worker_link}\n"
            f"📞 <b>Телефон заказчика:</b> {order.get('client_phone') or 'Не указан'}\n\n"
            f"🕐 <b>Время:</b>\n"
            f"📅 <b>Создан:</b> {order['created_at']}\n"
            f"✅ <b>Принят:</b> {order.get('completed_at') or 'В процессе'}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━"
        )
    else:
        # Короткий лог - заказ отменён или не завершён
        log_text = (
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"❌ <b>ЗАКАЗ ОТМЕНЁН #{order_id}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"👤 <b>Заказчик:</b> {client_link}\n"
            f"🔧 <b>Услуга:</b> {order['specialty']}\n"
            f"💰 <b>Бюджет:</b> {order['price']}₽\n"
            f"━━━━━━━━━━━━━━━━━━━━━━"
        )

    try:
        await bot.send_message(
            LOG_CHANNEL_ID,
            log_text,
            parse_mode="HTML",
            disable_web_page_preview=True
        )
        logger.info(f"✅ Лог отправлен в канал для заказа #{order_id}")
    except Exception as e:
        logger.error(f"❌ Не удалось отправить лог: {e}")


async def update_chat_order_assigned(order_id: int, worker_name: str):
    """Обновляет сообщение в чате, показывая что мастер назначен"""
    order = await get_order_with_chat_message(order_id)
    if not order or not order.get("chat_message_id"):
        return

    chat_id = SPECIALTY_CHATS.get(order["specialty"], 0)
    if not chat_id or chat_id == 0:
        return

    try:
        updated_text = (
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ <b>Заказ #{order_id} — МАСТЕР НАЗНАЧЕН!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🔧 <b>Требуется:</b> {order['specialty']}\n"
            f"📝 <b>Проблема:</b> {order['description']}\n"
            f"📍 <b>Адрес:</b> {order['address']}\n"
            f"💰 <b>Бюджет клиента:</b> {order['price']}₽\n\n"
            f"👷 <b>Исполнитель:</b> {worker_name}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━"
        )

        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=order["chat_message_id"],
            text=updated_text,
            parse_mode="HTML"
        )
        logger.info(f"✅ Сообщение в чате обновлено: заказ #{order_id} — мастер назначен")
    except Exception as e:
        logger.error(f"❌ Не удалось обновить сообщение в чате: {e}")


async def notify_client_and_chat(worker_id: int, order_id: int, price: int, bid_message: str, bid_id: int, worker):
    """Уведомляет клиента и обновляет сообщение в чате"""
    order = await get_order(order_id)
    bid_count = await get_bid_count_for_order(order_id)

    logger.info(f"📤 Попытка отправить уведомление клиенту {order['client_id']} о заказе #{order_id}")

    # Уведомляем клиента
    try:
        stars = "⭐" * int(worker["rating"]) if worker["rating"] > 0 else "🆕"
        notification_text = (
            f"🔔 <b>Новый отклик на ваш заказ!</b>\n\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📋 <b>Заказ:</b> #{order_id}\n"
            f"👷 <b>Мастер:</b> {worker['full_name']}\n"
            f"{stars} <b>Рейтинг:</b> {worker['rating']:.1f} ({worker['reviews_count']} отзывов)\n"
            f"💰 <b>Предложенная цена:</b> {price}₽\n"
            f"💬 <b>Комментарий мастера:</b> {bid_message or 'Без комментария'}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📊 <b>Всего откликов:</b> {bid_count}"
        )

        await bot.send_message(
            chat_id=order["client_id"],
            text=notification_text,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📋 Посмотреть все отклики", callback_data=f"view_bids_{order_id}")],
                [InlineKeyboardButton(text="✅ Выбрать этого мастера", callback_data=f"choose_bid_{bid_id}")]
            ])
        )
        logger.info(f"✅ Уведомление успешно отправлено клиенту {order['client_id']}")
    except Exception as e:
        logger.error(f"❌ Не удалось уведомить клиента {order['client_id']}: {e}", exc_info=True)

    # ===== РЕДАКТИРУЕМ СООБЩЕНИЕ В ЧАТЕ =====
    # Показываем обновлённый счётчик откликов, БЕЗ цены (чтобы не было обрушения)
    chat_id = SPECIALTY_CHATS.get(order["specialty"], 0)
    chat_message_id = order.get("chat_message_id") if order else None

    if chat_id and chat_id != 0 and chat_message_id:
        try:
            # Получаем username бота для deep link
            bot_info = await bot.get_me()
            bot_username = bot_info.username

            # Новое содержимое сообщения с обновлённым счётчиком
            updated_text = (
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆕 <b>Заказ #{order_id}</b>\n\n"
                f"🔧 <b>Требуется:</b> {order['specialty']}\n"
                f"📝 <b>Проблема:</b> {order['description']}\n"
                f"📍 <b>Адрес:</b> {order['address']}\n"
                f"💰 <b>Бюджет клиента:</b> {order['price']}₽\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"📊 <b>Откликов:</b> {bid_count}\n\n"
                f"Нажмите кнопку ниже, чтобы откликнуться:"
            )

            await bot.edit_message_text(
                chat_id=chat_id,
                message_id=chat_message_id,
                text=updated_text,
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(
                        text="✅ Принять заказ и предложить цену",
                        url=f"https://t.me/{bot_username}?start=bid_{order_id}"
                    )]
                ])
            )
            logger.info(f"✅ Сообщение в чате обновлено: заказ #{order_id}, откликов: {bid_count}")
        except Exception as e:
            logger.error(f"❌ Не удалось отредактировать сообщение в чате: {e}")
            # Если не получилось отредактировать — отправляем новое
            try:
                await bot.send_message(
                    chat_id,
                    f"📊 <b>Заказ #{order_id}</b> — откликнулся ещё один мастер!\n"
                    f"👥 <b>Всего откликов:</b> {bid_count}",
                    parse_mode="HTML"
                )
            except Exception:
                pass


# ===== ПРОСМОТР ОТКЛИКОВ (ДЛЯ КЛИЕНТА) =====

@router.callback_query(F.data.startswith("view_bids_"))
async def view_bids(callback: CallbackQuery):
    await callback.answer()
    order_id = int(callback.data.split("_")[2])
    order = await get_order(order_id)

    if not order:
        await callback.answer("❌ Заказ не найден", show_alert=True)
        return

    if order["client_id"] != callback.from_user.id:
        await callback.answer("⚠️ Это не ваш заказ!", show_alert=True)
        return

    # Проверяем, не выбран ли уже мастер
    if order["status"] == "accepted" and order["worker_id"]:
        chosen_worker = await get_worker(order["worker_id"])
        await callback.message.edit_text(
            f"✅ Вы уже выбрали мастера: <b>{chosen_worker['full_name']}</b>\n\n"
            f"Если хотите выбрать другого — нажмите кнопку ниже.",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="❌ Отказаться от мастера", callback_data=f"reject_chosen_{order_id}")],
                [InlineKeyboardButton(text="📋 Мои заказы", callback_data="my_orders_btn")]
            ])
        )
        return

    bids = await get_bids_for_order(order_id)

    if not bids:
        await callback.message.edit_text(
            f"📋 Заказ #{order_id}\n\n"
            f"Пока нет откликов. Ожидайте!",
        )
        return

    text = f"📋 <b>Отклики на заказ #{order_id}</b>\n\n"
    text += f"🔧 {order['specialty']}\n"
    text += f"📝 {order['description']}\n"
    text += f"💰 Ваш бюджет: {order['price']}₽\n\n"
    text += f"<b>Мастера откликнулись ({len(bids)}):</b>\n\n"

    keyboard = []
    for i, bid in enumerate(bids, 1):
        stars = "⭐" * int(bid["rating"]) if bid["rating"] > 0 else "🆕"

        # Проверяем, согласился ли мастер на цену заказчика
        if bid.get("accepted_client_price"):
            price_text = f"💵 Цена: {bid['proposed_price']}₽ <b>(согласился на вашу цену!)</b>"
        else:
            price_text = f"💵 Цена: {bid['proposed_price']}₽"

        text += (
            f"<b>{i}. {bid['full_name']}</b>\n"
            f"   {stars} {bid['rating']:.1f} ({bid['reviews_count']} отзывов)\n"
            f"   {price_text}\n"
            f"   📝 {bid['message'] or 'Без комментария'}\n\n"
        )
        keyboard.append([InlineKeyboardButton(
            text=f"✅ Выбрать: {bid['full_name']} ({bid['proposed_price']}₽)",
            callback_data=f"choose_bid_{bid['id']}"
        )])

    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard)
    )


@router.callback_query(F.data.startswith("choose_bid_"))
async def choose_bid(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    bid_id = int(callback.data.split("_")[2])
    order_data = await get_order_by_bid(bid_id)

    if not order_data:
        await callback.answer("❌ Отклик не найден", show_alert=True)
        return

    order = await get_order(order_data["order_id"])

    # Проверяем, что это владелец заказа
    if order["client_id"] != callback.from_user.id:
        await callback.answer("⚠️ Это не ваш заказ!", show_alert=True)
        return

    # Проверяем, не выбран ли уже другой мастер
    if order["status"] == "accepted" and order["worker_id"]:
        chosen_worker = await get_worker(order["worker_id"])
        await callback.answer(
            f"⚠️ Вы уже выбрали мастера: {chosen_worker['full_name']}!\n"
            f"Чтобы выбрать другого — откажитесь от текущего.",
            show_alert=True
        )
        return

    # Принимаем отклик
    bid = await accept_bid(bid_id)
    if not bid:
        await callback.answer("❌ Ошибка", show_alert=True)
        return

    worker = await get_worker(bid["worker_id"])

    # Сохраняем данные для следующего шага
    await state.update_data(
        chosen_order_id=order['id'],
        chosen_worker_id=bid["worker_id"],
        chosen_bid_id=bid_id,
        chosen_price=bid["proposed_price"]
    )

    # Предлагаем клиенту оставить номер
    phone_keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📞 Оставить свой номер", callback_data=f"leave_phone_{order['id']}")],
        [InlineKeyboardButton(text="⏭️ Пропустить", callback_data=f"skip_phone_{order['id']}")]
    ])

    await callback.message.edit_text(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>Мастер выбран!</b>\n\n"
        f"👷 <b>Мастер:</b> {worker['full_name']}\n"
        f"💵 <b>Цена:</b> {bid['proposed_price']}₽\n"
        f"📞 <b>Телефон мастера:</b> <code>{worker['phone']}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📱 <b>Хотите оставить свой номер мастеру?</b>\n"
        f"<i>💡 Так мастер сможет сам вам позвонить</i>",
        parse_mode="HTML",
        reply_markup=phone_keyboard
    )

    await state.set_state(ClientStates.waiting_for_phone)


# ===== КЛИЕНТ ОСТАВЛЯЕТ НОМЕР =====

@router.callback_query(ClientStates.waiting_for_phone, F.data.startswith("leave_phone_"))
async def leave_phone_prompt(callback: CallbackQuery, state: FSMContext):
    """Клиент нажал 'Оставить номер' - просим ввести номер"""
    await callback.answer()

    await callback.message.edit_text(
        f"📞 <b>Введите ваш номер телефона:</b>\n\n"
        f"<i>💡 Можно в любом формате: 89991234567, +79991234567, 79991234567</i>\n"
        f"<i>⚠️ Номер будет передан мастеру</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data=f"skip_phone_{callback.data.split('_')[2]}")]
        ])
    )

    # Устанавливаем состояние для ожидания ввода номера
    await state.set_state(ClientStates.waiting_for_phone)


@router.callback_query(ClientStates.waiting_for_phone, F.data.startswith("skip_phone_"))
async def skip_phone(callback: CallbackQuery, state: FSMContext):
    """Клиент нажал 'Пропустить' - не оставляем номер"""
    await callback.answer()

    data = await state.get_data()
    order_id = data["chosen_order_id"]
    worker_id = data["chosen_worker_id"]
    bid_id = data["chosen_bid_id"]
    price = data["chosen_price"]

    await state.clear()

    order = await get_order(order_id)
    worker = await get_worker(worker_id)

    # Обновляем сообщение клиента
    await callback.message.edit_text(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>Мастер выбран!</b>\n\n"
        f"👷 <b>Мастер:</b> {worker['full_name']}\n"
        f"💵 <b>Цена:</b> {price}₽\n"
        f"📞 <b>Телефон мастера:</b> <code>{worker['phone']}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📞 <b>Свяжитесь с мастером!</b>\n\n"
        f"<i>💡 Если передумаете — нажмите кнопку ниже</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отказаться от мастера", callback_data=f"reject_chosen_{order_id}")]
        ])
    )

    # Уведомляем исполнителя (без номера клиента)
    try:
        # Рассчитываем чистую прибыль (цена исполнителя минус комиссия)
        net_profit = int(price * (1 - COMMISSION_RATE))

        await bot.send_message(
            worker_id,
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎉 <b>Вас выбрали!</b>\n\n"
            f"📋 <b>Заказ:</b> #{order_id}\n"
            f"💵 <b>Ваша цена:</b> {price}₽\n"
            f"💰 <b>Ваша чистая прибыль:</b> {net_profit}₽\n"
            f"👤 <b>Клиент:</b> {callback.from_user.full_name}\n"
            f"📍 <b>Адрес:</b> {order['address']}\n"
            f"📝 <b>Проблема:</b> {order['description']}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📞 <b>Клиент свяжется с вами!</b>",
            parse_mode="HTML"
        )
    except Exception as e:
        logger.error(f"Не удалось уведомить исполнителя: {e}")

    # Уведомляем админа
    try:
        await bot.send_message(
            ADMIN_ID,
            f"✅ <b>Заказ #{order_id} принят!</b>\n\n"
            f"👷 {worker['full_name']}\n"
            f"💵 {price}₽",
            parse_mode="HTML"
        )
    except Exception:
        pass

    # Обновляем сообщение в чате
    await update_chat_order_assigned(order_id, worker['full_name'])

    # Отправляем лог
    await send_log(order_id, "completed")


@router.message(ClientStates.waiting_for_phone)
async def client_phone_input(message: Message, state: FSMContext):
    """Клиент ввёл номер телефона"""
    data = await state.get_data()
    order_id = data["chosen_order_id"]
    worker_id = data["chosen_worker_id"]
    price = data["chosen_price"]

    phone = message.text
    client_name = message.from_user.full_name

    # Сохраняем номер в заказе
    await update_client_phone(order_id, phone)

    await state.clear()

    order = await get_order(order_id)
    worker = await get_worker(worker_id)

    # Показываем клиенту подтверждение
    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>Мастер выбран!</b>\n\n"
        f"👷 <b>Мастер:</b> {worker['full_name']}\n"
        f"💵 <b>Цена:</b> {price}₽\n"
        f"📞 <b>Телефон мастера:</b> <code>{worker['phone']}</code>\n"
        f"📱 <b>Ваш номер:</b> <code>{phone}</code>\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📞 <b>Мастер свяжется с вами!</b>\n\n"
        f"<i>💡 Если передумаете — нажмите кнопку ниже</i>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отказаться от мастера", callback_data=f"reject_chosen_{order_id}")]
        ])
    )

    # Уведомляем исполнителя (с номером клиента)
    try:
        # Рассчитываем чистую прибыль (цена исполнителя минус комиссия)
        net_profit = int(price * (1 - COMMISSION_RATE))

        await bot.send_message(
            worker_id,
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎉 <b>Вас выбрали!</b>\n\n"
            f"📋 <b>Заказ:</b> #{order_id}\n"
            f"💵 <b>Ваша цена:</b> {price}₽\n"
            f"💰 <b>Ваша чистая прибыль:</b> {net_profit}₽\n"
            f"👤 <b>Клиент:</b> {client_name}\n"
            f"📱 <b>Номер клиента:</b> <code>{phone}</code>\n"
            f"📍 <b>Адрес:</b> {order['address']}\n"
            f"📝 <b>Проблема:</b> {order['description']}\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"📞 <b>Свяжитесь с клиентом!</b>",
            parse_mode="HTML"
        )
    except Exception as e:
        logger.error(f"Не удалось уведомить исполнителя: {e}")

    # Уведомляем админа
    try:
        await bot.send_message(
            ADMIN_ID,
            f"✅ <b>Заказ #{order_id} принят!</b>\n\n"
            f"👷 {worker['full_name']}\n"
            f"💵 {price}₽",
            parse_mode="HTML"
        )
    except Exception:
        pass

    # Обновляем сообщение в чате
    await update_chat_order_assigned(order_id, worker['full_name'])

    # Отправляем лог
    await send_log(order_id, "completed")


# ===== ОТКАЗ ОТ ВЫБРАННОГО МАСТЕРА =====

@router.callback_query(F.data.startswith("reject_chosen_"))
async def reject_chosen(callback: CallbackQuery):
    await callback.answer()
    order_id = int(callback.data.split("_")[2])
    order = await get_order(order_id)

    if not order:
        await callback.answer("❌ Заказ не найден", show_alert=True)
        return

    if order["client_id"] != callback.from_user.id:
        await callback.answer("⚠️ Это не ваш заказ!", show_alert=True)
        return

    old_worker_id = order["worker_id"]

    # Отменяем выбор
    await reject_bid(order_id)

    # Уведомляем старого исполнителя
    if old_worker_id:
        try:
            await bot.send_message(
                old_worker_id,
                f"❌ <b>Заказ #{order_id}</b>\n\n"
                f"Клиент отказался от ваших услуг.\n"
                f"Заказ снова открыт для откликов.",
                parse_mode="HTML"
            )
        except Exception:
            pass

    await callback.message.edit_text(
        f"❌ Вы отказались от мастера.\n\n"
        f"Заказ #{order_id} снова открыт для откликов.\n"
        f"Мастера могут откликнуться снова.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📋 Посмотреть отклики", callback_data=f"view_bids_{order_id}")]
        ])
    )

    # Уведомляем админа
    try:
        await bot.send_message(
            ADMIN_ID,
            f"❌ Клиент отказался от мастера по заказу #{order_id}",
        )
    except Exception:
        pass

    # Отправляем короткий лог об отмене
    await send_log(order_id, "cancelled")


async def get_order_by_bid(bid_id: int):
    """Получить данные заказа по ID отклика"""
    import aiosqlite
    from database import DB_PATH
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM bids WHERE id = ?", (bid_id,)
        ) as cursor:
            bid = await cursor.fetchone()
            return bid


# ===== СТАТЬ ИСПОЛНИТЕЛЕМ =====

@router.message(F.text == "👷 Стать исполнителем")
async def become_worker(message: Message, state: FSMContext):
    await state.clear()

    existing = await get_worker(message.from_user.id)
    if existing:
        await message.answer(
            f"ℹ️ Вы уже зарегистрированы!\n\n"
            f"👷 {existing['full_name']}\n"
            f"🔧 {existing['specialty']}\n"
            f"⭐ Рейтинг: {existing['rating']:.1f}",
            reply_markup=main_keyboard()
        )
        return

    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"👷 <b>Регистрация исполнителя</b>\n\n"
        f"📞 <b>Шаг 1/5:</b> Ваш контактный телефон:\n\n"
        f"<i>💡 Введите номер в формате: +79991234567</i>",
        parse_mode="HTML",
        reply_markup=back_keyboard()
    )
    await state.set_state(WorkerStates.waiting_for_phone)


@router.message(WorkerStates.waiting_for_phone)
async def worker_phone(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return
    logger.info(f"worker_phone: получен телефон {message.text}")
    await state.update_data(phone=message.text)
    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"🔧 <b>Шаг 2/5:</b> Выберите специализацию:\n\n"
        f"<i>💡 Выберите тип услуг, которые вы предоставляете</i>",
        parse_mode="HTML",
        reply_markup=specialty_keyboard()
    )
    await state.set_state(WorkerStates.waiting_for_specialty)
    logger.info(f"worker_phone: состояние установлено в waiting_for_specialty")


# ВАЖНО: этот хендлер ДО общего process_specialty!
@router.callback_query(WorkerStates.waiting_for_specialty, F.data.startswith("spec_"))
async def worker_specialty(callback: CallbackQuery, state: FSMContext):
    logger.info(f"✅ worker_specialty сработал! Callback: {callback.data}")
    await callback.answer()  # Убираем "часики" на кнопке!

    specialty = get_specialty_name(callback.data)
    await state.update_data(specialty=specialty)

    try:
        await callback.message.edit_text(
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ <b>Специализация:</b> {specialty}\n\n"
            f"📝 <b>Шаг 3/5:</b> Расскажите о себе\n\n"
            f"<i>💡 Опишите ваш опыт, навыки, достижения</i>",
            parse_mode="HTML",
            reply_markup=back_keyboard()
        )
    except Exception as e:
        logger.error(f"Ошибка edit_text: {e}")
        await callback.message.answer(
            f"✅ Специализация: {specialty}\n\n"
            f"Шаг 3/5: Расскажите о себе (опыт, навыки):",
            reply_markup=back_keyboard()
        )

    await state.set_state(WorkerStates.waiting_for_description)


@router.message(WorkerStates.waiting_for_specialty)
async def worker_specialty_text(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return
    await message.answer("⚠️ Нажмите кнопку выше ⬆️", reply_markup=specialty_keyboard())


@router.message(WorkerStates.waiting_for_description)
async def worker_description(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return
    await state.update_data(description=message.text)
    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>Шаг 4/5:</b> Минимальная стоимость услуг\n\n"
        f"<i>💡 Укажите минимальную цену в рублях, например: 1000</i>",
        parse_mode="HTML",
        reply_markup=back_keyboard()
    )
    await state.set_state(WorkerStates.waiting_for_price_min)


@router.message(WorkerStates.waiting_for_price_min)
async def worker_price_min(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return
    try:
        price_min = int(message.text)
        if price_min <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Введите сумму числом")
        return
    await state.update_data(price_min=price_min)
    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>Шаг 5/5:</b> Максимальная стоимость услуг\n\n"
        f"<i>💡 Укажите максимальную цену в рублях, например: 10000</i>",
        parse_mode="HTML",
        reply_markup=back_keyboard()
    )
    await state.set_state(WorkerStates.waiting_for_price_max)


@router.message(WorkerStates.waiting_for_price_max)
async def worker_price_max(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        return
    try:
        price_max = int(message.text)
        if price_max <= 0:
            raise ValueError
    except ValueError:
        await message.answer("❌ Введите сумму числом")
        return

    data = await state.get_data()

    await add_worker(
        user_id=message.from_user.id,
        username=message.from_user.username or "",
        full_name=message.from_user.full_name,
        phone=data["phone"],
        specialty=data["specialty"],
        description=data["description"],
        price_min=data["price_min"],
        price_max=price_max
    )

    await state.clear()

    await message.answer(
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>Регистрация завершена!</b>\n\n"
        f"👷 <b>Имя:</b> {message.from_user.full_name}\n"
        f"🔧 <b>Специализация:</b> {data['specialty']}\n"
        f"💰 <b>Диапазон цен:</b> {data['price_min']}₽ — {price_max}₽\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"⏳ <b>Ожидайте подтверждения администратора.</b>\n"
        f"<i>💡 После проверки добавляйтесь в чат мастеров!</i>",
        parse_mode="HTML",
        reply_markup=main_keyboard()
    )

    try:
        await bot.send_message(
            ADMIN_ID,
            f"🆕 <b>Новый исполнитель!</b>\n\n"
            f"👷 {message.from_user.full_name}\n"
            f"🔧 {data['specialty']}\n"
            f"📞 {data['phone']}\n\n"
            f"ID: <code>{message.from_user.id}</code>\n"
            f"/verify {message.from_user.id}",
            parse_mode="HTML"
        )
    except Exception:
        pass


# ===== МОИ ЗАКАЗЫ =====

@router.callback_query(F.data == "my_orders_btn")
async def my_orders_btn(callback: CallbackQuery):
    await callback.answer()
    await callback.message.edit_text("📋 Переход к заказам...")
    # Имитируем нажатие кнопки
    callback.message.text = "📋 Мои заказы"
    await my_orders(callback.message)


@router.message(F.text == "📋 Мои заказы")
async def my_orders(message: Message):
    worker = await get_worker(message.from_user.id)

    if worker:
        orders = await get_worker_orders(message.from_user.id)
        if not orders:
            await message.answer("📋 У вас пока нет заказов.", reply_markup=main_keyboard())
            return

        text = "📋 <b>Ваши заказы:</b>\n\n"
        for o in orders:
            status_emoji = {"new": "🆕", "accepted": "⏳", "completed": "✅", "cancelled": "❌"}.get(o["status"], "📋")
            text += (
                f"{status_emoji} #{o['id']} — {o['specialty']}\n"
                f"   💰 {o['price']}₽ | 📍 {o['address']}\n\n"
            )

        await message.answer(text, parse_mode="HTML", reply_markup=main_keyboard())
    else:
        orders = await get_client_orders(message.from_user.id)
        if not orders:
            await message.answer("📋 У вас пока нет заказов.", reply_markup=main_keyboard())
            return

        text = "📋 <b>Ваши заказы:</b>\n\n"
        keyboard = []

        for o in orders:
            status_emoji = {"new": "🆕", "accepted": "⏳", "completed": "✅", "cancelled": "❌"}.get(o["status"], "📋")
            text += (
                f"{status_emoji} #{o['id']} — {o['specialty']}\n"
                f"   💰 {o['price']}₽ | 📍 {o['address']}\n"
            )

            if o["status"] == "accepted" and o["worker_id"]:
                w = await get_worker(o["worker_id"])
                text += f"   👷 Мастер: {w['full_name']} | 📞 {w['phone']}\n"

            text += "\n"

            if o["status"] == "new":
                keyboard.append([InlineKeyboardButton(
                    text=f"📋 Отклики #{o['id']}",
                    callback_data=f"view_bids_{o['id']}"
                )])

            if o["status"] == "completed" and o["worker_id"]:
                keyboard.append([InlineKeyboardButton(
                    text=f"⭐ Оценить #{o['id']}",
                    callback_data=f"review_{o['id']}"
                )])

        await message.answer(text, parse_mode="HTML",
                           reply_markup=InlineKeyboardMarkup(inline_keyboard=keyboard) if keyboard else main_keyboard())


# ===== ОТЗЫВЫ =====

@router.callback_query(F.data.startswith("review_"))
async def start_review(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    order_id = int(callback.data.split("_")[1])
    order = await get_order(order_id)

    if not order:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    await state.update_data(review_order_id=order_id, review_worker_id=order["worker_id"])

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⭐", callback_data="rating_1")],
        [InlineKeyboardButton(text="⭐⭐", callback_data="rating_2")],
        [InlineKeyboardButton(text="⭐⭐⭐", callback_data="rating_3")],
        [InlineKeyboardButton(text="⭐⭐⭐⭐", callback_data="rating_4")],
        [InlineKeyboardButton(text="⭐⭐⭐⭐⭐", callback_data="rating_5")],
    ])

    await callback.message.edit_text(f"⭐ Оцените заказ #{order_id}:", reply_markup=kb)
    await state.set_state(ClientStates.waiting_for_review_rating)


@router.callback_query(ClientStates.waiting_for_review_rating, F.data.startswith("rating_"))
async def process_rating(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    rating = int(callback.data.split("_")[1])
    await state.update_data(review_rating=rating)
    await callback.message.edit_text(f"✅ Оценка: {'⭐' * rating}\n\nНапишите отзыв (или /skip):")
    await state.set_state(ClientStates.waiting_for_review_text)


@router.message(ClientStates.waiting_for_review_text)
async def process_review_text(message: Message, state: FSMContext):
    data = await state.get_data()
    review_text = message.text if message.text != "/skip" else "Без комментария"

    await add_review(
        order_id=data["review_order_id"],
        client_id=message.from_user.id,
        worker_id=data["review_worker_id"],
        rating=data["review_rating"],
        text=review_text
    )

    await state.clear()
    await message.answer("✅ Спасибо за отзыв!", reply_markup=main_keyboard())


# ===== АДМИН-КОМАНДЫ =====

@router.message(Command("verify"))
async def admin_verify(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: /verify <user_id>")
        return
    try:
        worker_id = int(args[1])
    except ValueError:
        await message.answer("❌ Некорректный ID")
        return
    worker = await get_worker(worker_id)
    if not worker:
        await message.answer("❌ Исполнитель не найден")
        return
    await verify_worker(worker_id)
    await message.answer(f"✅ {worker['full_name']} подтверждён!")
    try:
        await bot.send_message(worker_id, "✅ Ваш аккаунт подтверждён! Теперь вы будете получать заказы.")
    except Exception:
        pass


@router.message(Command("stats"))
async def admin_stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    total_commission = await get_total_commission()
    workers = await get_all_workers()
    await message.answer(
        f"📊 <b>Статистика:</b>\n\n"
        f"👷 Исполнителей: {len(workers)}\n"
        f"💰 Заработано: {total_commission}₽\n"
        f"📈 Комиссия: {int(COMMISSION_RATE * 100)}%",
        parse_mode="HTML"
    )


@router.message(Command("complete"))
async def complete_order_cmd(message: Message):
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: /complete <order_id>")
        return
    try:
        order_id = int(args[1])
    except ValueError:
        await message.answer("❌ Некорректный ID")
        return
    order = await get_order(order_id)
    if not order:
        await message.answer("❌ Заказ не найден")
        return
    await complete_order(order_id)
    await message.answer(f"✅ Заказ #{order_id} завершён!")
    try:
        await bot.send_message(
            order["client_id"],
            f"✅ Заказ #{order_id} выполнен! Оцените мастера в «Мои заказы»."
        )
    except Exception:
        pass


# Убрал fallback хендлер - он мешал регистрации исполнителей


# ===== ЗАПУСК =====

async def main():
    await init_db()
    logger.info("База данных инициализирована")
    logger.info("Бот запущен!")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
