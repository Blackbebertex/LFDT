import os
import time
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager
from selenium.common.exceptions import TimeoutException, NoSuchElementException, WebDriverException

FAILED_LINKS_FOLDER = "failed_links"
FAILED_ARTICLES_FILE = "failed_articles.txt"
ARTICLES_FOLDER = "articles_"

def safe_make_folder(folder):
    os.makedirs(folder, exist_ok=True)

def store_failed_links(failed_links, folder=FAILED_LINKS_FOLDER, filename=FAILED_ARTICLES_FILE):
    safe_make_folder(folder)
    outpath = os.path.join(folder, filename)
    with open(outpath, "a", encoding="utf-8") as f:
        for idx, url in failed_links:
            f.write(f"{idx}\t{url}\n")
    print(f"Stored {len(failed_links)} failed links in {outpath}")

def setup_driver(headless=False):
    options = Options()
    if headless:
        options.add_argument("--headless")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                         "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36")
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=options)
    driver.set_page_load_timeout(60)
    return driver

def safe_get_text(driver, by, selector):
    try:
        return driver.find_element(by, selector).text.strip()
    except NoSuchElementException:
        return ''

def safe_get_texts(driver, by, selector):
    try:
        return [el.text.strip() for el in driver.find_elements(by, selector) if el.text.strip()]
    except NoSuchElementException:
        return []

def fetch_and_save_article(driver, idx, url, folder):
    try:
        print(f"[Article {idx}] Fetching: {url}")
        driver.get(url)
        time.sleep(2)

        title = safe_get_text(driver, By.CSS_SELECTOR, ".c-article-title")
        identifiers = safe_get_texts(driver, By.CSS_SELECTOR, ".c-article-identifiers__item")
        main_content = safe_get_text(driver, By.CSS_SELECTOR, ".u-serif.js-main-column")

        out_text = ""
        if title: out_text += f"Title: {title}\n\n"
        if identifiers: out_text += "Identifiers:\n" + "\n".join(identifiers) + "\n\n"
        if main_content: out_text += main_content

        file_path = os.path.join(folder, f"article{idx}.txt")
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(out_text)

        print(f"[Article {idx}] Saved successfully: {file_path}")
        return True

    except Exception as e:
        print(f"[Article {idx}] Failed: {e}")
        return False

def get_article_links_from_search(driver, search_url, possible_selectors=None):
    possible_selectors = possible_selectors or [
        "a.app-card-open__link", "a.c-card__link", "a[href*='article']"
    ]
    try:
        driver.get(search_url)
        time.sleep(3)

        all_links = []
        for sel in possible_selectors:
            links = driver.find_elements(By.CSS_SELECTOR, sel)
            hrefs = [link.get_attribute("href") for link in links if link.get_attribute("href")]
            print(f"Selector '{sel}' found {len(hrefs)} links")
            all_links.extend(hrefs)

        unique_links = list(dict.fromkeys(all_links))
        return unique_links

    except WebDriverException as e:
        print(f"⚠️ Driver error while loading {search_url}: {e}")
        return []

def main():
    base_url = (
        "https://link.springer.com/search?new-search=true"
        "&featureFlags.book-accessibility-search=true&query=research&date=m3&sortBy=newestFirst"
    )

    safe_make_folder(ARTICLES_FOLDER)
    driver = setup_driver(headless=False)

    article_global_index = 1
    page_num = 1

    try:
        while True:
            # Check if the driver is still alive
            try:
                if not driver.window_handles:
                    print("⚠️ Browser window was closed. Restarting...")
                    driver.quit()
                    driver = setup_driver(headless=False)
            except Exception:
                print("⚠️ Window handle check failed. Restarting driver...")
                driver.quit()
                driver = setup_driver(headless=False)

            search_url = f"{base_url}&page={page_num}" if page_num > 1 else base_url
            print(f"\n🔍 Fetching search results page {page_num}: {search_url}")

            article_links = get_article_links_from_search(driver, search_url)
            if not article_links:
                print("❌ No article links found on this page. Ending loop.")
                break

            print(f"Found {len(article_links)} article links on page {page_num}")
            failed_links = []

            for idx, url in enumerate(article_links, start=article_global_index):
                success = fetch_and_save_article(driver, idx, url, ARTICLES_FOLDER)
                if not success:
                    failed_links.append((idx, url))

            if failed_links:
                store_failed_links(failed_links)

            article_global_index += len(article_links)
            page_num += 1
            print("✅ Waiting 10 seconds before next page...\n")
            time.sleep(10)

    finally:
        driver.quit()
        print("🧹 Browser closed. Script finished.")

if __name__ == "__main__":
    main()
