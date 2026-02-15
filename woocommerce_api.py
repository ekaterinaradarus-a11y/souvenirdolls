# File: woocommerce_api.py — модуль для работы с WooCommerce API
# Задачи: загрузка всех товаров с сайта, синхронизация остатков

import os
import re
from woocommerce import API
from dotenv import load_dotenv
import logging

# Загружаем переменные из .env
load_dotenv()

# Настройка логирования
logger = logging.getLogger(__name__)

# Параметры подключения к WooCommerce
WC_URL = os.getenv("WOOCOMMERCE_URL")
WC_CONSUMER_KEY = os.getenv("WOOCOMMERCE_CONSUMER_KEY")
WC_CONSUMER_SECRET = os.getenv("WOOCOMMERCE_CONSUMER_SECRET")

# Проверяем, что все данные есть
if not all([WC_URL, WC_CONSUMER_KEY, WC_CONSUMER_SECRET]):
    logger.warning("⚠️ Не все параметры WooCommerce API указаны в .env")
    WC_AVAILABLE = False
else:
    WC_AVAILABLE = True
    # Создаем подключение к API
    wcapi = API(
        url=WC_URL,
        consumer_key=WC_CONSUMER_KEY,
        consumer_secret=WC_CONSUMER_SECRET,
        version="wc/v3",
        timeout=30
    )


def fetch_all_products(per_page=100):
    """Загружает ВСЕ товары в наличии с сайта"""
    if not WC_AVAILABLE:
        logger.error("WooCommerce API не настроен")
        return []
    
    all_products = []
    page = 1
    total_pages = 1
    
    logger.info("🔄 Начинаем загрузку всех товаров с сайта...")
    
    try:
        while page <= total_pages:
            response = wcapi.get("products", params={
                "per_page": per_page,
                "page": page,
                "status": "publish",
                "stock_status": "instock"
            })
            
            if response.status_code == 200:
                products = response.json()
                total_pages = int(response.headers.get('X-WP-TotalPages', 1))
                
                transformed = transform_products(products)
                all_products.extend(transformed)
                
                logger.info(f"📦 Страница {page}/{total_pages}: загружено {len(products)} товаров")
                page += 1
            else:
                logger.error(f"❌ Ошибка загрузки страницы {page}: {response.status_code}")
                break
        
        logger.info(f"✅ Всего загружено {len(all_products)} товаров в наличии")
        return all_products
        
    except Exception as e:
        logger.error(f"❌ Ошибка при загрузке каталога: {e}")
        return []


def transform_products(woo_products):
    """
    Преобразует товары из формата WooCommerce в наш внутренний формат
    """
    transformed = []
    
    for product in woo_products:
        # Базовая информация
        new_product = {
            "id": product["id"],
            "name": product["name"],
            "price": float(product["price"] or 0),
            "description": strip_html(product.get("description", "")),
            "short_description": strip_html(product.get("short_description", "")),
            "in_stock": product.get("in_stock", True),
            "stock_quantity": product.get("stock_quantity", 0),
            "image_url": None,
            "sku": product.get("sku", ""),
        }
        
        # Правильно получаем изображение
        images = product.get("images", [])
        if images and len(images) > 0:
            # Берем первое изображение
            img_url = images[0].get("src")
            # Если ссылка относительная, делаем её абсолютной
            if img_url and img_url.startswith('/'):
                img_url = f"https://souvenirdolls.com{img_url}"
            new_product["image_url"] = img_url
            logger.debug(f"📸 Изображение для {product['name']}: {img_url}")
        else:
            new_product["image_url"] = None
            logger.debug(f"⚠️ Нет изображения для {product['name']}")
        
        transformed.append(new_product)
    
    return transformed


def strip_html(text):
    """Удаляет HTML-теги из текста"""
    if not text:
        return ""
    # Удаляем HTML-теги
    text = re.sub(r'<[^>]+>', ' ', text)
    # Удаляем лишние пробелы
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def get_product_by_id(product_id):
    """Получает конкретный товар по ID"""
    if not WC_AVAILABLE:
        return None
    
    try:
        response = wcapi.get(f"products/{product_id}")
        if response.status_code == 200:
            product = response.json()
            transformed = transform_products([product])
            return transformed[0] if transformed else None
        else:
            logger.error(f"❌ Ошибка загрузки товара {product_id}: {response.status_code}")
            return None
    except Exception as e:
        logger.error(f"❌ Ошибка при запросе товара {product_id}: {e}")
        return None


if __name__ == "__main__":
    # Тестирование
    logging.basicConfig(level=logging.INFO)
    
    print("🔍 Тестируем загрузку товаров с изображениями...")
    products = fetch_all_products(per_page=10)
    
    if products:
        print(f"\n✅ Загружено {len(products)} товаров:")
        for i, p in enumerate(products[:5]):
            print(f"\n{i+1}. {p['name']}")
            print(f"   Цена: {p['price']} ₽")
            print(f"   Артикул: {p['sku']}")
            print(f"   Фото: {p['image_url'] or 'НЕТ'}")
            print(f"   В наличии: {'Да' if p['in_stock'] else 'Нет'}")
    else:
        print("❌ Не удалось загрузить товары")