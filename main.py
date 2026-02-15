# File: main.py — основной бот для Telegram-магазина фарфоровых кукол

import os
import logging
import asyncio
from datetime import datetime, timedelta
from dotenv import load_dotenv
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ConversationHandler,
    ContextTypes,
)

# Импортируем наш модуль для работы с WooCommerce
import woocommerce_api as wc

# Загружаем переменные из .env
load_dotenv()
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID")
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME")
BOT_USERNAME = os.getenv("BOT_USERNAME")

# Настройка логирования
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", 
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Отключаем подробные логи от httpx
logging.getLogger("httpx").setLevel(logging.WARNING)

# Проверяем, что токен и ID админа заданы
if not TELEGRAM_TOKEN:
    raise ValueError("❌ TELEGRAM_TOKEN не найден в .env")
if not ADMIN_CHAT_ID:
    raise ValueError("❌ ADMIN_CHAT_ID не найден в .env")
if not ADMIN_USERNAME:
    ADMIN_USERNAME = "@admin_username"
    logger.warning("⚠️ ADMIN_USERNAME не найден в .env, используется @admin_username")

# Состояния диалога
(
    MAIN_MENU,           # Экран 1: Стартовый
    CATALOG,             # Экран 2: Каталог
    PRODUCT_CARD,        # Экран 3: Карточка товара
    CART,                # Экран 4: Корзина
    DELIVERY_TYPE,       # Экран 5: Оформление доставки
    SEARCH_INPUT,        # Состояние ввода поискового запроса
) = range(6)


# ---------- Кэширование каталога ----------
cached_catalog = {
    "products": [],
    "last_update": None,
    "in_stock_only": True
}

async def update_catalog(force=False, in_stock_only=True):
    """Обновляет кэш каталога с сайта"""
    global cached_catalog
    
    now = datetime.now()
    if not force and cached_catalog["last_update"]:
        if now - cached_catalog["last_update"] < timedelta(hours=1):
            logger.info("📦 Используем кэш каталога")
            return cached_catalog["products"]
    
    logger.info("🔄 Обновляем каталог с сайта...")
    
    if in_stock_only:
        products = wc.fetch_all_products(per_page=100)
    else:
        products = wc.fetch_all_products_including_out_of_stock(per_page=100)
    
    if products:
        cached_catalog["products"] = products
        cached_catalog["last_update"] = now
        cached_catalog["in_stock_only"] = in_stock_only
        logger.info(f"✅ Каталог обновлен: {len(products)} товаров")
    else:
        logger.error("❌ Не удалось обновить каталог")
    
    return products


# ---------- Функция для уменьшения фото ----------
def get_thumbnail_url(image_url, size=300):
    """Добавляет параметры для уменьшения фото"""
    if not image_url:
        return None
    
    # Для WordPress с добавлением параметров
    if 'wp-content/uploads' in image_url:
        # Добавляем параметр размера
        if '?' in image_url:
            return f"{image_url}&w={size}"
        else:
            return f"{image_url}?w={size}"
    
    return image_url


# ---------- Функция для обновления главного меню ----------
async def update_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обновляет главное меню с актуальным счетчиком корзины"""
    cart = context.user_data.get("cart", {})
    cart_count = sum(cart.values())
    cart_button_text = f"🛒 Корзина" + (f" ({cart_count})" if cart_count > 0 else "")
    
    reply_keyboard = [
        [KeyboardButton(cart_button_text)],
        [KeyboardButton("🏠 Главное меню"), KeyboardButton("🔍 Поиск")]
    ]
    reply_markup = ReplyKeyboardMarkup(reply_keyboard, resize_keyboard=True)
    
    return reply_markup


# ---------- Функция для генерации ссылки на товар ----------
def generate_product_link(product_id):
    """Генерирует ссылку на товар для бота (deep linking)"""
    if not BOT_USERNAME:
        logger.warning("⚠️ BOT_USERNAME не найден в .env, ссылки на товары не будут работать")
        return "#"
    return f"https://t.me/{BOT_USERNAME}?start=product_{product_id}"


# ---------- Экран 1: Стартовый ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Отправляет стартовое сообщение с кнопками."""
    
    # Проверяем, есть ли deep link на товар
    deep_link_product = context.user_data.get("deep_link_product")
    if deep_link_product:
        logger.info(f"🔗 Deep link: показываем товар {deep_link_product} сразу после старта")
        # Сначала показываем каталог (чтобы была навигация)
        await show_catalog(update, context)
        # Затем показываем карточку товара
        return await show_product_card_by_id(update, context, deep_link_product)
    
    # Обычный старт без deep link
    keyboard = [
        [KeyboardButton("🛍 Каталог")],
        [KeyboardButton("📝 Напишите нам"), KeyboardButton("🔒 Политика конфиденциальности")],
    ]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    
    # Сохраняем корзину, но очищаем временные данные
    cart = context.user_data.get("cart", {})
    context.user_data.clear()
    context.user_data["cart"] = cart
    
    await update.message.reply_text(
        "🌸 Добро пожаловать в магазин фарфоровых кукол!\n\n"
        "Здесь вы найдете уникальные предметы для подарка или коллекции.",
        reply_markup=reply_markup,
    )
    return MAIN_MENU


# ---------- Вспомогательная функция для показа товара по ID ----------
async def show_product_card_by_id(update: Update, context: ContextTypes.DEFAULT_TYPE, product_id: int) -> int:
    """Показывает карточку товара по ID (используется для deep linking)"""
    
    logger.info(f"🔍 Deep link: открываем товар ID: {product_id}")
    
    # Получаем каталог
    catalog = cached_catalog["products"]
    product = next((p for p in catalog if p["id"] == product_id), None)
    
    if not product:
        logger.error(f"❌ Товар {product_id} не найден при deep link!")
        await update.message.reply_text("😔 Товар не найден.")
        return await show_catalog(update, context)
    
    # Формируем текст карточки
    text = f"✨ *{product['name']}*\n\n"
    text += f"💰 *Цена:* {product['price']} ₽\n"
    if product.get('sku'):
        text += f"📦 *Артикул:* {product['sku']}\n"
    
    in_stock = product.get('in_stock', True)
    text += f"✅ *Наличие:* {'В наличии' if in_stock else 'Нет в наличии'}\n\n"
    
    # Добавляем описание (обрезаем если слишком длинное)
    description = product['description']
    if len(description) > 500:
        description = description[:500] + "..."
    text += f"📝 *Описание:*\n{description}"
    
    # Получаем корзину
    cart = context.user_data.get("cart", {})
    current_count = cart.get(str(product_id), 0)
    
    # Кнопки управления
    keyboard = []
    
    if current_count > 0:
        keyboard.append([
            InlineKeyboardButton("➖", callback_data=f"cart_remove_one_{product_id}"),
            InlineKeyboardButton(f"В корзине: {current_count}", callback_data="noop"),
            InlineKeyboardButton("➕", callback_data=f"cart_add_one_{product_id}")
        ])
        keyboard.append([InlineKeyboardButton("🗑 Удалить из корзины", callback_data=f"cart_remove_all_{product_id}")])
    else:
        keyboard.append([InlineKeyboardButton("🛒 Добавить в корзину", callback_data=f"cart_add_one_{product_id}")])
    
    # Кнопка поделиться
    keyboard.append([InlineKeyboardButton("🔗 Поделиться товаром", callback_data=f"share_product_{product_id}")])
    
    # Кнопка возврата в каталог
    keyboard.append([InlineKeyboardButton("◀️ В каталог", callback_data="back_to_catalog")])
    
    # Отправляем фото
    if product.get('image_url'):
        try:
            await context.bot.send_photo(
                chat_id=update.effective_chat.id,
                photo=product['image_url'],
                caption=text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.error(f"❌ Ошибка отправки фото: {e}")
            await context.bot.send_message(
                chat_id=update.effective_chat.id,
                text=text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
    else:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
    
    # Отправляем главное меню
    reply_markup = await update_main_menu(update, context)
    await context.bot.send_message(
        chat_id=update.effective_chat.id,
        text="🏠 Используйте меню для навигации:",
        reply_markup=reply_markup
    )
    
    return PRODUCT_CARD


# ---------- Обработчик главного меню ----------
async def handle_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Обрабатывает нажатия кнопок главного меню."""
    text = update.message.text

    if text == "🛍 Каталог":
        return await show_catalog(update, context)
    
    elif text.startswith("🛒 Корзина"):
        return await show_cart(update, context)
    
    elif text == "📝 Напишите нам":
        await update.message.reply_text(
            f"📧 info@russiandolls.ru\n"
            f"Или напишите администратору: {ADMIN_USERNAME}"
        )
        return MAIN_MENU
    
    elif text == "🔒 Политика конфиденциальности":
        await update.message.reply_text(
            "🔒 Политика конфиденциальности\n\n"
            "Мы собираем и обрабатываем ваши персональные данные только для выполнения заказа.\n"
            "Полный текст: https://russiandolls.ru/privacy"
        )
        return MAIN_MENU
    
    elif text == "🔍 Поиск":
        await update.message.reply_text("🔎 Введите текст для поиска:")
        return SEARCH_INPUT
    
    elif text == "🏠 Главное меню":
        return await start(update, context)
    
    else:
        await update.message.reply_text("Пожалуйста, воспользуйтесь кнопками меню.")
        return MAIN_MENU


# ---------- Экран 2: Каталог с фотографиями ----------
async def show_catalog(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Показывает каталог товаров с фотографиями."""
    
    catalog = cached_catalog["products"].copy()
    
    if not catalog:
        await update.message.reply_text(
            "😔 Товары временно недоступны. Попробуйте позже.",
            reply_markup=await update_main_menu(update, context)
        )
        return CATALOG
    
    # Применяем сортировку
    sort_order = context.user_data.get("sort_order", "default")
    if sort_order == "asc":
        catalog.sort(key=lambda x: x["price"])
    elif sort_order == "desc":
        catalog.sort(key=lambda x: x["price"], reverse=True)
    
    context.user_data["current_catalog"] = catalog
    context.user_data["catalog_page"] = 0
    
    # Очищаем предыдущие сообщения каталога
    if "catalog_messages" in context.user_data:
        for msg_id in context.user_data["catalog_messages"]:
            try:
                await context.bot.delete_message(
                    chat_id=update.effective_chat.id,
                    message_id=msg_id
                )
            except:
                pass
    
    context.user_data["catalog_messages"] = []
    
    # Показываем первую страницу каталога
    await show_catalog_page(update, context, 0)
    
    return CATALOG


async def show_catalog_page(update: Update, context: ContextTypes.DEFAULT_TYPE, page=0):
    """Показывает одну страницу каталога с товарами (3 товара на страницу)."""
    catalog = context.user_data.get("current_catalog", cached_catalog["products"])
    chat_id = update.effective_chat.id
    
    # 3 товара на странице для компактности
    items_per_page = 3
    total_pages = (len(catalog) + items_per_page - 1) // items_per_page
    page = max(0, min(page, total_pages - 1))
    context.user_data["catalog_page"] = page
    
    start_idx = page * items_per_page
    end_idx = min(start_idx + items_per_page, len(catalog))
    
    # Удаляем старые сообщения каталога
    if "catalog_messages" in context.user_data:
        for msg_id in context.user_data["catalog_messages"]:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=msg_id)
            except:
                pass
    
    context.user_data["catalog_messages"] = []
    
    # Отправляем каждый товар с фото
    for i in range(start_idx, end_idx):
        product = catalog[i]
        
        text = f"*{product['name']}*\n"
        text += f"💰 *Цена:* {product['price']} ₽\n"
        if product.get('sku'):
            text += f"📦 *Артикул:* {product['sku']}\n"
        
        # Кнопки для товара
        keyboard = [
            [
                InlineKeyboardButton("🛒 В корзину", callback_data=f"catalog_add_{product['id']}"),
                InlineKeyboardButton("🔍 Подробнее", callback_data=f"show_product_{product['id']}")
            ],
            [
                InlineKeyboardButton("🔗 Поделиться", callback_data=f"share_product_{product['id']}")
            ]
        ]
        
        # Отправляем фото, если есть
        if product.get('image_url'):
            try:
                # Получаем URL для уменьшенного фото
                thumb_url = get_thumbnail_url(product['image_url'], 300)
                
                msg = await context.bot.send_photo(
                    chat_id=chat_id,
                    photo=thumb_url,
                    caption=text,
                    reply_markup=InlineKeyboardMarkup(keyboard),
                    parse_mode="Markdown"
                )
                context.user_data["catalog_messages"].append(msg.message_id)
            except Exception as e:
                logger.error(f"Ошибка отправки фото для {product['name']}: {e}")
                msg = await context.bot.send_message(
                    chat_id=chat_id,
                    text=text + "\n\n_Фото временно недоступно_",
                    reply_markup=InlineKeyboardMarkup(keyboard),
                    parse_mode="Markdown"
                )
                context.user_data["catalog_messages"].append(msg.message_id)
        else:
            msg = await context.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
            context.user_data["catalog_messages"].append(msg.message_id)
    
    # Кнопки навигации по страницам
    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton("◀️ Предыдущая", callback_data="catalog_prev_page"))
    if page < total_pages - 1:
        nav_buttons.append(InlineKeyboardButton("Следующая ▶️", callback_data="catalog_next_page"))
    
    nav_keyboard = []
    if nav_buttons:
        nav_keyboard.append(nav_buttons)
    nav_keyboard.append([InlineKeyboardButton("💰 Сортировка", callback_data="sort_menu")])
    
    nav_text = f"📄 Страница {page + 1} из {total_pages}"
    
    msg = await context.bot.send_message(
        chat_id=chat_id,
        text=nav_text,
        reply_markup=InlineKeyboardMarkup(nav_keyboard)
    )
    context.user_data["catalog_messages"].append(msg.message_id)
    
    # Отправляем главное меню отдельно (без точки)
    reply_markup = await update_main_menu(update, context)
    menu_msg = await context.bot.send_message(
        chat_id=chat_id,
        text="🏠 Используйте меню для навигации:",
        reply_markup=reply_markup
    )
    context.user_data["catalog_messages"].append(menu_msg.message_id)


# ---------- Экран 3: Карточка товара ----------
async def show_product_card(update: Update, context: ContextTypes.DEFAULT_TYPE, product_id: int) -> int:
    """Показывает детальную карточку товара с фото."""
    query = update.callback_query
    
    logger.info(f"🔍 Открываем товар ID: {product_id}")
    
    catalog = context.user_data.get("current_catalog", cached_catalog["products"])
    product = next((p for p in catalog if p["id"] == product_id), None)
    
    if not product:
        logger.error(f"❌ Товар {product_id} не найден!")
        await query.edit_message_text("Товар не найден")
        return CATALOG
    
    # Формируем текст карточки
    text = f"✨ *{product['name']}*\n\n"
    text += f"💰 *Цена:* {product['price']} ₽\n"
    if product.get('sku'):
        text += f"📦 *Артикул:* {product['sku']}\n"
    
    in_stock = product.get('in_stock', True)
    text += f"✅ *Наличие:* {'В наличии' if in_stock else 'Нет в наличии'}\n\n"
    
    # Добавляем описание (обрезаем если слишком длинное)
    description = product['description']
    if len(description) > 500:
        description = description[:500] + "..."
    text += f"📝 *Описание:*\n{description}"
    
    # Получаем корзину
    cart = context.user_data.get("cart", {})
    current_count = cart.get(str(product_id), 0)
    
    # Кнопки управления
    keyboard = []
    
    if current_count > 0:
        keyboard.append([
            InlineKeyboardButton("➖", callback_data=f"cart_remove_one_{product_id}"),
            InlineKeyboardButton(f"В корзине: {current_count}", callback_data="noop"),
            InlineKeyboardButton("➕", callback_data=f"cart_add_one_{product_id}")
        ])
        keyboard.append([InlineKeyboardButton("🗑 Удалить из корзины", callback_data=f"cart_remove_all_{product_id}")])
    else:
        keyboard.append([InlineKeyboardButton("🛒 Добавить в корзину", callback_data=f"cart_add_one_{product_id}")])
    
    # Кнопка поделиться
    keyboard.append([InlineKeyboardButton("🔗 Поделиться товаром", callback_data=f"share_product_{product_id}")])
    
    # Кнопка возврата в каталог
    keyboard.append([InlineKeyboardButton("◀️ В каталог", callback_data="back_to_catalog")])
    
    # Отправляем фото
    if product.get('image_url'):
        try:
            await query.message.delete()
            await context.bot.send_photo(
                chat_id=query.message.chat_id,
                photo=product['image_url'],
                caption=text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.error(f"❌ Ошибка отправки фото: {e}")
            await query.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="Markdown"
            )
    else:
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
    
    return PRODUCT_CARD


# ---------- Экран 4: Корзина ----------
async def show_cart(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Показывает корзину."""
    
    cart = context.user_data.get("cart", {})
    catalog = cached_catalog["products"]
    
    if not cart:
        text = "🛒 *Ваша корзина пуста*"
        keyboard = [[InlineKeyboardButton("🛍 В каталог", callback_data="go_to_catalog")]]
    else:
        text = "🛒 *Ваша корзина:*\n\n"
        total = 0
        
        for product_id_str, count in cart.items():
            product_id = int(product_id_str)
            product = next((p for p in catalog if p["id"] == product_id), None)
            if product:
                price = product['price'] * count
                total += price
                text += f"• {product['name']}\n"
                text += f"  {count} шт. x {product['price']} ₽ = {price} ₽\n\n"
        
        text += f"\n💰 *ИТОГО: {total} ₽*"
        
        keyboard = [
            [InlineKeyboardButton("📦 Оформить заказ", callback_data="checkout")],
            [InlineKeyboardButton("🗑 Очистить корзину", callback_data="clear_cart")],
            [InlineKeyboardButton("🛍 Продолжить покупки", callback_data="go_to_catalog")]
        ]
    
    if update.callback_query:
        await update.callback_query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
        chat_id = update.callback_query.message.chat_id
    else:
        await update.message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
        chat_id = update.message.chat_id
    
    # Отправляем главное меню отдельно (без точки)
    reply_markup = await update_main_menu(update, context)
    await context.bot.send_message(
        chat_id=chat_id,
        text="🏠 Используйте меню для навигации:",
        reply_markup=reply_markup
    )
    
    return CART


# ---------- Обработчик inline-кнопок ----------
async def catalog_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Обрабатывает все inline-кнопки."""
    query = update.callback_query
    await query.answer()
    
    data = query.data
    
    # Навигация по страницам каталога
    if data == "catalog_next_page":
        page = context.user_data.get("catalog_page", 0) + 1
        await show_catalog_page(update, context, page)
        return CATALOG
    
    elif data == "catalog_prev_page":
        page = context.user_data.get("catalog_page", 0) - 1
        await show_catalog_page(update, context, page)
        return CATALOG
    
    # Добавить в корзину прямо из каталога
    elif data.startswith("catalog_add_"):
        product_id = int(data.split("_")[2])
        cart = context.user_data.get("cart", {})
        cart[str(product_id)] = cart.get(str(product_id), 0) + 1
        context.user_data["cart"] = cart
        
        # Визуальный сигнал (галочка)
        await query.answer("✅ Товар добавлен в корзину!", show_alert=False)
        
        # Остаемся в каталоге
        return CATALOG
    
    # Поделиться товаром
    elif data.startswith("share_product_"):
        product_id = int(data.split("_")[2])
        product_link = generate_product_link(product_id)
        
        # Создаем сообщение для пересылки
        share_text = f"🔍 Посмотрите этот товар в нашем магазине!\n\n"
        share_text += f"👉 {product_link}"
        
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=share_text
        )
        return CATALOG
    
    # Показать товар
    elif data.startswith("show_product_"):
        product_id = int(data.split("_")[2])
        return await show_product_card(update, context, product_id)
    
    # Добавить в корзину из карточки
    elif data.startswith("cart_add_one_"):
        product_id = int(data.split("_")[3])
        cart = context.user_data.get("cart", {})
        cart[str(product_id)] = cart.get(str(product_id), 0) + 1
        context.user_data["cart"] = cart
        
        # Визуальный сигнал
        await query.answer("✅ Товар добавлен в корзину!", show_alert=False)
        
        return await show_product_card(update, context, product_id)
    
    # Убрать один товар
    elif data.startswith("cart_remove_one_"):
        product_id = int(data.split("_")[3])
        cart = context.user_data.get("cart", {})
        if str(product_id) in cart:
            cart[str(product_id)] -= 1
            if cart[str(product_id)] <= 0:
                del cart[str(product_id)]
            context.user_data["cart"] = cart
        await query.answer("➖ Товар удален из корзины", show_alert=False)
        return await show_product_card(update, context, product_id)
    
    # Удалить все товары этого типа
    elif data.startswith("cart_remove_all_"):
        product_id = int(data.split("_")[3])
        cart = context.user_data.get("cart", {})
        if str(product_id) in cart:
            del cart[str(product_id)]
            context.user_data["cart"] = cart
        await query.answer("🗑 Товары удалены из корзины", show_alert=False)
        return await show_product_card(update, context, product_id)
    
    # Очистить корзину
    elif data == "clear_cart":
        context.user_data["cart"] = {}
        await query.answer("🗑 Корзина очищена", show_alert=False)
        await show_cart(update, context)
        return CART
    
    # Перейти в корзину
    elif data == "go_to_cart":
        return await show_cart(update, context)
    
    # Вернуться в каталог
    elif data == "go_to_catalog":
        await show_catalog_page(update, context, 0)
        return CATALOG
    
    elif data == "back_to_catalog":
        await show_catalog_page(update, context, context.user_data.get("catalog_page", 0))
        return CATALOG
    
    # Меню сортировки
    elif data == "sort_menu":
        keyboard = [
            [InlineKeyboardButton("💰 Сначала дешёвые", callback_data="sort_asc")],
            [InlineKeyboardButton("💰 Сначала дорогие", callback_data="sort_desc")],
            [InlineKeyboardButton("◀️ Назад", callback_data="back_to_catalog")],
        ]
        await query.edit_message_text(
            "Выберите сортировку:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return CATALOG
    
    elif data == "sort_asc":
        context.user_data["sort_order"] = "asc"
        catalog = cached_catalog["products"].copy()
        catalog.sort(key=lambda x: x["price"])
        context.user_data["current_catalog"] = catalog
        context.user_data["catalog_page"] = 0
        await show_catalog_page(update, context, 0)
        return CATALOG
    
    elif data == "sort_desc":
        context.user_data["sort_order"] = "desc"
        catalog = cached_catalog["products"].copy()
        catalog.sort(key=lambda x: x["price"], reverse=True)
        context.user_data["current_catalog"] = catalog
        context.user_data["catalog_page"] = 0
        await show_catalog_page(update, context, 0)
        return CATALOG
    
    # Заглушка
    elif data == "noop":
        return CATALOG
    
    # Оформление заказа
    elif data == "checkout":
        await query.edit_message_text(
            "📦 Оформление заказа\n\n"
            "Эта функция будет добавлена в следующей версии."
        )
        return CART


# ---------- Поиск ----------
async def handle_search_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Обрабатывает ввод поискового запроса."""
    query_text = update.message.text.lower()
    catalog = cached_catalog["products"]
    
    if not catalog:
        await update.message.reply_text("😔 Каталог временно недоступен.")
        return CATALOG
    
    # Ищем по названию, описанию и артикулу
    results = [
        p for p in catalog
        if query_text in p["name"].lower() 
        or query_text in p["description"].lower()
        or (p.get("sku") and query_text in p["sku"].lower())
    ]
    
    if not results:
        await update.message.reply_text(
            "😔 Ничего не найдено.",
            reply_markup=await update_main_menu(update, context)
        )
        return CATALOG
    
    context.user_data["current_catalog"] = results
    context.user_data["catalog_page"] = 0
    
    # Очищаем предыдущие сообщения
    if "catalog_messages" in context.user_data:
        for msg_id in context.user_data["catalog_messages"]:
            try:
                await context.bot.delete_message(
                    chat_id=update.effective_chat.id,
                    message_id=msg_id
                )
            except:
                pass
    
    context.user_data["catalog_messages"] = []
    
    # Показываем результаты поиска
    await show_catalog_page(update, context, 0)
    return CATALOG


# ---------- Обработчик текстовых сообщений ----------
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Обрабатывает текстовые сообщения."""
    text = update.message.text
    
    if text == "🛍 Каталог":
        return await show_catalog(update, context)
    elif text.startswith("🛒 Корзина"):
        return await show_cart(update, context)
    elif text == "🏠 Главное меню":
        return await start(update, context)
    elif text == "🔍 Поиск":
        await update.message.reply_text("🔎 Введите текст для поиска:")
        return SEARCH_INPUT
    else:
        await update.message.reply_text(
            "Используйте кнопки меню.",
            reply_markup=await update_main_menu(update, context)
        )
        return MAIN_MENU


# ---------- Обработчик неизвестных команд ----------
async def unknown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Реакция на неизвестные команды."""
    await update.message.reply_text("Воспользуйтесь /start для перезапуска.")


# ---------- Точка входа ----------
async def post_init(application: Application) -> None:
    """Действия после инициализации бота."""
    await update_catalog()
    logger.info("🚀 Бот запущен и готов к работе")


def main() -> None:
    """Запуск бота."""
    
    application = Application.builder().token(TELEGRAM_TOKEN).post_init(post_init).build()

    # ЕДИНСТВЕННЫЙ обработчик для /start
    async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Обрабатывает /start с параметром и без"""
        args = context.args
        if args and args[0].startswith("product_"):
            product_id = int(args[0].split("_")[1])
            logger.info(f"🔗 Deep link: получен /start с товаром {product_id}")
            # Сохраняем ID товара в user_data
            context.user_data["deep_link_product"] = product_id
            # Показываем стартовое сообщение (которое обработает deep link)
            return await start(update, context)
        else:
            # Обычный /start без параметров
            return await start(update, context)
    
    # Сначала добавляем ConversationHandler
    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start_handler)],
        states={
            MAIN_MENU: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_main_menu)
            ],
            CATALOG: [
                CallbackQueryHandler(catalog_callback_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text),
            ],
            PRODUCT_CARD: [
                CallbackQueryHandler(catalog_callback_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text),
            ],
            CART: [
                CallbackQueryHandler(catalog_callback_handler),
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text),
            ],
            SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_search_input),
            ],
        },
        fallbacks=[CommandHandler("start", start_handler)],
    )

    application.add_handler(conv_handler)
    
    application.add_handler(MessageHandler(filters.COMMAND, unknown))

    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()