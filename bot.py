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

        # Прокручуємо сторінку, щоб завантажилися товари.
        for _ in range(12):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1200)

        items = page.evaluate("""
        () => {
            return Array.from(document.querySelectorAll('a[href*="/tovar/"]'))
                .map(a => {
                    let el = a;
                    let card = null;

                    for (let i = 0; i < 8 && el; i++, el = el.parentElement) {
                        const text = el.innerText || "";
                        const img = el.querySelector("img");
                        if (img && /[0-9][0-9\\s]*₴/.test(text)) {
                            card = el;
                            break;
                        }
                    }

                    if (!card) return null;

                    const text = card.innerText || "";
                    const image = card.querySelector("img");
                    const imageUrl = image
                        ? (image.currentSrc || image.src ||
                           image.getAttribute("data-src") || "")
                        : "";

                    return {
                        url: a.href,
                        anchorText: a.innerText || "",
                        text: text,
                        image: imageUrl
                    };
                })
                .filter(Boolean);
        }
        """)

        browser.close()

    for item in items:
        url = item["url"].split("?")[0]
        text = item["text"]

        price_matches = re.findall(r"\d[\d\s]*\s*₴", text)
        if not price_matches:
            continue

        lines = [x.strip() for x in text.splitlines() if x.strip()]
        title = item["anchorText"].strip()

        if len(title) < 5:
            title = next(
                (x for x in lines
                 if len(x) > 8
                 and "₴" not in x
                 and x.upper() != "NEW"
                 and not re.search(r"характеристик|відгук|^[0-9., ]+$", x, re.I)),
                ""
            )

        if not title:
            continue

        products[url] = {
            "id": url,
            "name": title,
            "price": price_matches[-1].strip(),
            "image": item["image"],
            "url": url
        }

    if not products:
        raise RuntimeError("Не вдалося знайти товари на сторінці Dnipro-M")

    return products


def telegram_send(product):
    api = f"https://api.telegram.org/bot{TOKEN}/sendPhoto"

    caption = (
        f"<b>{html.escape(product['name'])}</b>\n\n"
        f"💰 Ціна: <b>{html.escape(product['price'])}</b>\n\n"
        f"🔗 <a href=\"{html.escape(product['url'], quote=True)}\">Переглянути товар</a>"
    )

    data = {
        "chat_id": CHAT_ID,
        "photo": product["image"],
        "caption": caption,
        "parse_mode": "HTML"
    }

    request = urllib.request.Request(
        api,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))

        if not result.get("ok"):
            raise RuntimeError(str(result))

    except Exception:
        # Якщо фото не відправилося, надсилаємо текстове повідомлення.
        text = (
            f"<b>{html.escape(product['name'])}</b>\n"
            f"💰 Ціна: <b>{html.escape(product['price'])}</b>\n"
            f"🔗 <a href=\"{html.escape(product['url'], quote=True)}\">Переглянути товар</a>"
        )

        api = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
        data = {
            "chat_id": CHAT_ID,
            "text": text,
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
        telegram_send({
        "name": "ТЕСТ БОТА Dnipro-M — перевірка повідомлень",
        "price": "Тест",
        "image": "",
        "url": SITE_URL
    })
    products = get_products()
    current_ids = set(products.keys())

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
