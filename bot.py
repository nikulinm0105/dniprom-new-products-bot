import os
import re
import json
import html
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

SITE_URL = "https://dnipro-m.ua/novynky/"
STATE_FILE = Path("seen_products.json")

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]



def get_products():
    products = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(locale="uk-UA")
        page.goto(SITE_URL, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(7000)

        # Завантажуємо товари, прокручуючи сторінку.
        stable_rounds = 0
        previous_count = 0

        for _ in range(40):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1200)

            count = page.locator('a[href*="/tovar/"]').count()

            if count == previous_count:
                stable_rounds += 1
            else:
                stable_rounds = 0

            previous_count = count

            if stable_rounds >= 5:
                break

        items = page.evaluate("""
        () => {
            return Array.from(
                document.querySelectorAll('a[href*="/tovar/"]')
            ).map(a => {
                let el = a;
                let card = null;

                for (let i = 0; i < 8 && el; i++, el = el.parentElement) {
                    const text = (el.innerText || "").trim();

                    if (text.length > 5 && text.length < 1500) {
                        card = el;
                        break;
                    }
                }

                if (!card) card = a.parentElement;

                const image = card
                    ? card.querySelector("img")
                    : null;

                return {
                    url: a.href,
                    anchorText: a.innerText || "",
                    text: card ? card.innerText || "" : "",
                    image: image
                        ? image.currentSrc || image.src ||
                          image.getAttribute("data-src") || ""
                        : ""
                };
            });
        }
        """)

        browser.close()

    for item in items:
        url = item["url"].split("?")[0]
        text = item["text"]
        lines = [x.strip() for x in text.splitlines() if x.strip()]

        title = item["anchorText"].strip()

        if len(title) < 5:
            title = next(
                (
                    x for x in lines
                    if len(x) > 8
                    and "₴" not in x
                    and x.upper() != "NEW"
                    and not re.search(
                        r"характеристик|відгук|^[0-9., ]+$",
                        x,
                        re.I
                    )
                ),
                ""
            )

        if not title:
            continue

        price_matches = re.findall(r"\d[\d\s]*\s*₴", text)
        price = price_matches[-1].strip() if price_matches else "Ще не вказана"

        lower_text = text.lower()

        if any(x in lower_text for x in [
            "немає в наявності",
            "немає у наявності",
            "відсутній",
            "недоступний"
        ]):
            availability = "Немає в наявності"
        elif any(x in lower_text for x in [
            "в наявності",
            "є в наявності"
        ]):
            availability = "Є в наявності"
        else:
            availability = "Статус на сторінці не вказаний"

        products[url] = {
            "id": url,
            "name": title,
            "price": price,
            "availability": availability,
            "image": item["image"],
            "url": url
        }

    if not products:
        raise RuntimeError(
            "Не знайдено товарів на сторінці новинок Dnipro-M"
        )

    return products

def telegram_send(product):
    name = html.escape(product["name"])
    price = html.escape(product.get("price", "Ще не вказана"))
    availability = html.escape(
        product.get("availability", "Статус не вказаний")
    )
    url = html.escape(product["url"], quote=True)

    caption = (
        f"<b>{name}</b>\n\n"
        f"💰 Ціна: <b>{price}</b>\n"
        f"📦 Наявність: {availability}\n\n"
        f'🔗 <a href="{url}">Переглянути товар</a>'
    )

    image = product.get("image", "")

    if image and image.startswith("http"):
        try:
            api = f"https://api.telegram.org/bot{TOKEN}/sendPhoto"
            data = {
                "chat_id": CHAT_ID,
                "photo": image,
                "caption": caption,
                "parse_mode": "HTML"
            }

            request = urllib.request.Request(
                api,
                data=json.dumps(data).encode("utf-8"),
                headers={"Content-Type": "application/json"}
            )

            with urllib.request.urlopen(request, timeout=30) as response:
                result = json.loads(response.read().decode("utf-8"))

            if result.get("ok"):
                return

        except Exception as e:
            print("Не вдалося надіслати фото:", e)

    api = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    data = {
        "chat_id": CHAT_ID,
        "text": caption,
        "parse_mode": "HTML"
    }

    request = urllib.request.Request(
        api,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.loads(response.read().decode("utf-8"))

    if not result.get("ok"):
        raise RuntimeError(str(result))
def main():
    products = get_products()
    current_ids = set(products.keys())
    
    print(f"Усього знайдено товарів: {len(products)}")

    if not STATE_FILE.exists():
        STATE_FILE.write_text(
            json.dumps(sorted(current_ids), ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        print(f"Перший запуск: збережено {len(current_ids)} товарів. Повідомлень немає.")
        return

    old_ids = set(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    new_ids = current_ids - old_ids

    for product_id in sorted(new_ids):
        telegram_send(products[product_id])
        print("Надіслано:", products[product_id]["name"])

    STATE_FILE.write_text(
        json.dumps(sorted(old_ids | current_ids), ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print(f"Перевірка завершена. Нових товарів: {len(new_ids)}")


if __name__ == "__main__":
    main()
