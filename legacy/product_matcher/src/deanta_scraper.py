import cloudscraper
from bs4 import BeautifulSoup
import pandas as pd
import time
from urllib.parse import urljoin
import re
import os

# --- Configuration ---
BASE_URL = "https://deantawood.co.uk"
PRODUCTS_URL = "https://deantawood.co.uk/products/"
PAGINATION_TEMPLATE = "https://deantawood.co.uk/products/page/{}/"
TOTAL_PAGES = 32

def create_scraper():
    """Creates a Cloudscraper instance to bypass Cloudflare protection."""
    return cloudscraper.create_scraper(
        browser={'browser': 'chrome', 'platform': 'windows', 'mobile': False}
    )

def get_product_links(scraper, listing_url):
    print(f"  Fetching: {listing_url}")
    try:
        response = scraper.get(listing_url, timeout=15)
        response.raise_for_status()
    except Exception as e:
        print(f"  [Error] Failed to load listing: {e}")
        return []

    soup = BeautifulSoup(response.content, 'html.parser')
    
    links = set()
    
    # STRATEGY 1: WooCommerce Standard Loop Link (Most reliable)
    # Looks for <a class="woocommerce-LoopProduct-link ...">
    for a in soup.select('.woocommerce-LoopProduct-link'):
        href = a.get('href')
        if href:
            links.add(urljoin(BASE_URL, href))
            
    # STRATEGY 2: Generic Product Grid (Fallback)
    # Looks for any link inside a list item with class "product"
    if not links:
        for a in soup.select('li.product a'):
            href = a.get('href')
            # Filter out "Add to cart" buttons
            if href and 'add-to-cart' not in href:
                links.add(urljoin(BASE_URL, href))

    # DEBUG: If still 0, print ALL links on page to diagnose
    if not links:
        print("  [DEBUG] No product links matched selectors. Dumping first 5 links found:")
        all_links = [a.get('href') for a in soup.find_all('a', href=True)]
        for l in all_links[:5]:
            print(f"    - {l}")
            
    return list(links)

def parse_deanta_product(scraper, url,debug = False):
    try:
        response = scraper.get(url, timeout=15)
        if response.status_code == 404: return []
    except Exception:
        return []

    soup = BeautifulSoup(response.content, 'html.parser')

    # 1. Extract Title
    title_tag = soup.find('h1')
    product_title = title_tag.text.strip() if title_tag else "Unknown Product"

    # 2. Extract ALL Attributes Dynamically
    attributes = {}
    
    # Locate Table
    table = soup.find('table', class_='shop_attributes')
    if not table:
        tab_div = soup.find('div', id='tab-additional_information')
        if tab_div: table = tab_div.find('table')
    if not table:
        header = soup.find(string=re.compile("Additional Information"))
        if header:
            parent = header.find_parent('div')
            if parent: table = parent.find('table')

    if table:
        for row in table.find_all('tr'):
            th = row.find('th')
            td = row.find('td')
            if th and td:
                # Clean the Key: "Size*" -> "Size", "Handle Finish:" -> "Handle Finish"
                raw_key = th.get_text(strip=True)
                key = raw_key.replace('*', '').replace(':', '').strip()
                val = td.get_text(strip=True)
                
                # Store in dictionary
                attributes[key] = val

    # 3. Row Generation Logic
    extracted_rows = []
    
    # Check if we have a 'Size' (or 'Sizes') field to split by
    # We prioritize 'Size', then 'Sizes', then 'Dimensions' for splitting
    size_key = None
    if 'Size' in attributes: size_key = 'Size'
    elif 'Sizes' in attributes: size_key = 'Sizes'
    # Note: We usually DON'T split 'Skirting Dimensions' or 'Architrave Dimensions' 
    # as they tend to be single strings, not lists.
    
    if size_key:
        # --- CASE A: Product has Variants (Doors) ---
        sizes_str = attributes[size_key]
        sizes_str = sizes_str.replace('|', ',') # Normalize
        size_list = [s.strip() for s in sizes_str.split(',')]
        
        for size_variant in size_list:
            row_data = {
                'Product_Title': product_title,
                'Source_URL': url,
                'Is_Variant_Row': True,
                'Variant_Value': size_variant, # The specific size for this row
            }
            # Merge ALL other attributes into this row
            row_data.update(attributes)
            extracted_rows.append(row_data)
            
    else:
        # --- CASE B: Product has No Size Variants (Handles, Skirting, etc.) ---
        row_data = {
            'Product_Title': product_title,
            'Source_URL': url,
            'Is_Variant_Row': False,
            'Variant_Value': 'N/A',
        }
        # Merge ALL attributes
        row_data.update(attributes)
        extracted_rows.append(row_data)

    return extracted_rows


def run_deanta_scraper():
    all_data = []
    scraper = create_scraper()
    
    print(f"--- Starting Deanta Scraper (Pages 1 to {TOTAL_PAGES}) ---")

    for page_num in range(1, TOTAL_PAGES + 1):
        if page_num == 1:
            url = PRODUCTS_URL
        else:
            url = PAGINATION_TEMPLATE.format(page_num)
            
        print(f"\nProcessing Page {page_num}...")
        
        product_links = get_product_links(scraper, url)
        print(f"  -> Found {len(product_links)} products.")
        
        for i, link in enumerate(product_links):
            # Enable debug print for the very first product to check keys
            show_debug = (page_num == 1 and i == 0)

            # print(f"    Scraping: {link}") # Uncomment for verbose output
            product_variants = parse_deanta_product(scraper, link,debug=show_debug)
            if product_variants:
                all_data.extend(product_variants)
            
            # Politeness sleep
            time.sleep(0.5)
            
    if all_data:
            df = pd.DataFrame(all_data)
            
            # 1. Define the folder name
            output_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')
            
            # 2. Create the folder if it doesn't exist
            os.makedirs(output_folder, exist_ok=True)
            
            # 3. Join the folder and filename safely
            filename = 'deanta_products_raw.csv'
            file_path = os.path.join(output_folder, filename)
            
            print(f"\nSuccess! Extracted {len(df)} total rows.")
            
            # 4. Save to the new path
            df.to_csv(file_path, index=False)
            print(f"Saved to {file_path}")
    else:
        print("No data extracted.")

if __name__ == "__main__":
    run_deanta_scraper()