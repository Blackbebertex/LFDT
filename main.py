import os
import asyncio
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError


FAILED_LINKS_FOLDER = "failed_links"
FAILED_ARTICLES_FILE = "failed_articles.txt"


def safe_make_folder(folder):
    os.makedirs(folder, exist_ok=True)


def store_failed_links(failed_links, folder=FAILED_LINKS_FOLDER, filename=FAILED_ARTICLES_FILE):
    """Store failed (index, url) tuples to a file inside a folder."""
    safe_make_folder(folder)
    outpath = os.path.join(folder, filename)
    with open(outpath, "a", encoding="utf-8") as f:
        for idx, url in failed_links:
            f.write(f"{idx}\t{url}\n")
    print(f"Stored {len(failed_links)} failed links in {outpath}")


async def safe_get_text(page, selector):
    try:
        locator = page.locator(selector).first
        return await locator.inner_text()
    except Exception:
        return ''


async def safe_get_texts(page, selector):
    try:
        locs = page.locator(selector)
        count = await locs.count()
        return [await locs.nth(i).inner_text() for i in range(count)]
    except Exception:
        return []


async def fetch_and_save_article(
    playwright, idx, url, folder,
    timeout=120000, launch_timeout=300000,
    headless=True, max_retries=1  # set to 1 to avoid retries here
):
    for attempt in range(1, max_retries + 1):
        browser = None
        context = None
        page = None
        try:
            browser = await playwright.chromium.launch(headless=headless, timeout=launch_timeout)
            context = await browser.new_context(user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/114.0.0.0 Safari/537.36"
            ))

            async def block_resources(route):
                if route.request.resource_type in ["image", "font", "stylesheet"]:
                    await route.abort()
                else:
                    await route.continue_()

            page = await context.new_page()
            await page.route("**/*", block_resources)

            print(f"[Article {idx}] Fetching (Attempt {attempt}): {url}")
            await page.goto(url, wait_until='networkidle', timeout=timeout)

            title = (await safe_get_text(page, '.c-article-title')).strip()
            identifiers = [s.strip() for s in await safe_get_texts(page, '.c-article-identifiers__item')]
            main_content = (await safe_get_text(page, '.u-serif.js-main-column')).strip()

            out_text = ''
            if title:
                out_text += f"Title: {title}\n\n"
            if identifiers:
                out_text += "Identifiers:\n" + "\n".join(identifiers) + "\n\n"
            if main_content:
                out_text += main_content

            file_path = os.path.join(folder, f"article{idx}.txt")
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(out_text)

            print(f"[Article {idx}] Saved successfully: {file_path}")

            await page.close()
            await context.close()
            await browser.close()
            return True

        except PlaywrightTimeoutError as e:
            print(f"[Article {idx}] Timeout on attempt {attempt}: {e}")
        except Exception as e:
            print(f"[Article {idx}] Error on attempt {attempt}: {e}")
        finally:
            try:
                if page:
                    await page.close()
                if context:
                    await context.close()
                if browser:
                    await browser.close()
            except Exception:
                pass

        if attempt < max_retries:
            print(f"[Article {idx}] Retrying after 10 seconds...")
            await asyncio.sleep(10)

    print(f"[Article {idx}] Failed after {max_retries} attempts.")
    return False


async def get_article_links_from_search(
    playwright, search_url,
    timeout=60000, launch_timeout=300000, headless=True
):
    browser = None
    context = None
    page = None
    try:
        browser = await playwright.chromium.launch(headless=headless, timeout=launch_timeout)
        context = await browser.new_context(user_agent=(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/114.0.0.0 Safari/537.36"
        ))
        page = await context.new_page()

        print(f"[Search] Fetching: {search_url}")
        await page.goto(search_url, wait_until='networkidle', timeout=timeout)
        article_links = await page.eval_on_selector_all(
            'a.app-card-open__link',
            'elements => elements.map(el => el.href)'
        )

        await page.close()
        await context.close()
        await browser.close()

        return article_links[:20]  # Limit to first 20 links

    except Exception as e:
        print(f"Error fetching search page {search_url}: {e}")
        try:
            if page:
                await page.close()
            if context:
                await context.close()
            if browser:
                await browser.close()
        except Exception:
            pass
        return []


async def fetch_articles_for_page(
    playwright, page_article_links, start_idx, folder,
    concurrency=6, headless=True
):
    semaphore = asyncio.Semaphore(concurrency)
    indexed_urls = list(enumerate(page_article_links, start=start_idx))
    failed_links = []

    async def sem_fetch(idx, url):
        async with semaphore:
            success = await fetch_and_save_article(
                playwright, idx, url, folder, headless=headless, max_retries=1
            )
            if not success:
                failed_links.append((idx, url))

    tasks = [sem_fetch(idx, url) for idx, url in indexed_urls]
    await asyncio.gather(*tasks)

    if failed_links:
        store_failed_links(failed_links)

    if failed_links:
        print(f"\nFailed to fetch {len(failed_links)} articles:")
        for idx, url in failed_links:
            print(f"  - Article {idx}: {url}")
    return failed_links


async def main():
    base_url = (
        "https://link.springer.com/search?new-search=true"
        "&featureFlags.book-accessibility-search=true"
        "&query=research&date=m3&dateFrom=&dateTo=&sortBy=newestFirst"
    )
    articles_folder = "articles_"
    safe_make_folder(articles_folder)

    article_global_index = 1  # Keep a global index across pages
    page_num = 1

    while True:
        search_url = f"{base_url}&page={page_num}" if page_num > 1 else base_url
        print(f"\nFetching search results page {page_num}: {search_url}")

        async with async_playwright() as playwright:
            page_article_links = await get_article_links_from_search(playwright, search_url)
            if not page_article_links:
                print(f"No articles found on page {page_num}. Ending.")
                break

            print(f"Found {len(page_article_links)} articles on page {page_num}")

            # Fetch and save articles for this page (no retries, fail logged immediately)
            await fetch_articles_for_page(
                playwright,
                page_article_links,
                article_global_index,
                articles_folder,
                concurrency=6,
                headless=True,
            )

            article_global_index += len(page_article_links)

        # Release resources and wait before next page
        print("✅ Resources released. Waiting 10 seconds before next page...\n")
        await asyncio.sleep(10)

        page_num += 1


if __name__ == "__main__":
    asyncio.run(main())
