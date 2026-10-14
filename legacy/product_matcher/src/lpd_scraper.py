import requests
from bs4 import BeautifulSoup
import pandas as pd
import time
from urllib.parse import urljoin
import os

# --- Configuration ---
START_URL = "https://lpddoors.co.uk/products/"
TOTAL_PAGES = 65  # Set to 65 based on your observation
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
}

def get_pagination_pattern(soup, base_url):
    """
    Finds the link to page '2' to determine the URL structure for pagination.
    Returns a format string like 'https://lpddoors.co.uk/products/page/{}/'
    """
    # Look for a pagination link with the text "2"
    page_2_link = soup.find('a', string='2')
    
    if page_2_link and page_2_link.get('href'):
        href = page_2_link['href']
        full_url = urljoin(base_url, href)
        
        # Replace '2' with '{}' to create a template
        if 'page/2' in full_url:
            return full_url.replace('page/2', 'page/{}')
        elif 'paged=2' in full_url:
            return full_url.replace('paged=2', 'paged={}')
        elif 'page=2' in full_url:
            return full_url.replace('page=2', 'page={}')
        else:
            # Fallback for generic replacement if pattern isn't obvious
            return full_url.replace('2', '{}')
            
    # Default fallback if detection fails (Common WordPress pattern)
    return base_url.rstrip('/') + "/page/{}/"

def get_product_links(url):
    """Fetches a listing page and extracts product URLs."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        response.raise_for_status()
    except Exception as e:
        print(f"  [Error] Could not load listing page {url}: {e}")
        return []

    soup = BeautifulSoup(response.content, 'html.parser')
    
    links = set()
    # Find all links that contain '/products/' but are not the main listing page
    for a_tag in soup.find_all('a', href=True):
        href = a_tag['href']
        full_url = urljoin(url, href)
        
        # Filter to keep only likely product pages
        if '/products/' in full_url and full_url != START_URL and len(full_url) > len(START_URL) + 5:
            # Avoid pagination links (which usually contain /page/)
            if '/page/' not in full_url:
                links.add(full_url)
                
    return list(links)

def parse_product_page(url):
    """Scrapes technical specs, full breadcrumb path, and finish from a single product page."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=10)
        if response.status_code == 404:
            return []
    except Exception:
        return []

    soup = BeautifulSoup(response.content, 'html.parser')

    # 1. Extract Title
    title_tag = soup.find('h1')
    product_title = title_tag.text.strip() if title_tag else "Unknown Product"

    # 2. Extract Full Breadcrumb (Updated)
    breadcrumb_path = "Unknown"
    
    # Find the link that says "Products"
    products_link = soup.find('a', string=lambda t: t and 'Products' in t)
    
    if products_link:
        # Find the container holding the breadcrumbs
        breadcrumb_container = products_link.parent
        while breadcrumb_container and len(breadcrumb_container.find_all('a')) < 2:
            breadcrumb_container = breadcrumb_container.parent
            
        if breadcrumb_container:
            # Extract text from ALL links found in this container
            # This captures: Home, Products, Internal Doors, Oak, etc.
            links = [a.get_text(strip=True) for a in breadcrumb_container.find_all('a')]
            
            # Join them into a single string
            if links:
                breadcrumb_path = " | ".join(links)

    # 4. Extract Table
    target_table = None
    for table in soup.find_all('table'):
        if 'width' in table.text.lower() or 'height' in table.text.lower():
            target_table = table
            break
            
    if not target_table:
        return []

    # Pass the full breadcrumb path to the processing function
    return process_table_data(target_table, product_title, url, breadcrumb_path)

def process_table_data(table, title, url, breadcrumb_path):
    """Converts the HTML table into row-based data for each product code."""
    rows = table.find_all('tr')
    grid = []
    
    # Extract text from cells
    for row in rows:
        cells = [c.get_text(strip=True) for c in row.find_all(['td', 'th'])]
        if cells:
            grid.append(cells)

    if not grid:
        return []

    # Find the row that contains the Product Codes
    code_row_idx = -1
    for idx, row_data in enumerate(grid):
        if row_data and 'Code' in row_data[0]:
            code_row_idx = idx
            break
    
    if code_row_idx == -1:
        return []

    num_variants = len(grid[code_row_idx]) - 1
    extracted_products = []
    
    # Iterate through each column (Product Variant)
    for col_idx in range(1, num_variants + 1):
        product_data = {
            'Parent_Product_Page': title,
            'Source_URL': url,
            'Breadcrumb_Path': breadcrumb_path, # <--- Contains "Home | Products | Internal Doors..."
        }
        
        for row_data in grid:
            if len(row_data) > col_idx:
                key = row_data[0].replace('/', '').replace('.', '').strip() 
                value = row_data[col_idx]
                product_data[key] = value
        
        if 'Code' in product_data and product_data['Code']:
            extracted_products.append(product_data)
            
    return extracted_products

def run_scraper():
    all_data = []
    
    print("--- Initializing Scraper ---")
    
    # 1. Determine Pagination Pattern from Page 1
    try:
        resp = requests.get(START_URL, headers=HEADERS)
        soup = BeautifulSoup(resp.content, 'html.parser')
        url_template = get_pagination_pattern(soup, START_URL)
        print(f"Detected Pagination Pattern: {url_template}")
    except Exception as e:
        print(f"Error checking page 1: {e}")
        # Fallback to standard WordPress pagination if detection fails
        url_template = "https://lpddoors.co.uk/products/page/{}/"
        print(f"Using fallback pattern: {url_template}")

    # 2. Main Loop
    for page_num in range(1, TOTAL_PAGES + 1):
        # Construct URL (Page 1 is usually just base URL, but /page/1/ often works too)
        if page_num == 1:
            current_listing_url = START_URL
        else:
            current_listing_url = url_template.format(page_num)
            
        print(f"\nProcessing Listing Page {page_num}/{TOTAL_PAGES}...")
        
        product_links = get_product_links(current_listing_url)
        print(f"  -> Found {len(product_links)} products.")
        
        for link in product_links:
            products = parse_product_page(link)
            if products:
                all_data.extend(products)
                # print(f"    + Scraped {len(products)} variants from {products[0]['Parent_Product_Page']}")
            
            # Politeness delay (crucial for 700+ pages)
            time.sleep(0.2)
            
    # 3. Export
    if all_data:
        df = pd.DataFrame(all_data)
        
        # Clean up: Set Code as index
        if 'Code' in df.columns:
            df.set_index('Code', inplace=True)
            
        print(f"\n--- Scraping Complete ---")
        print(f"Total Unique Codes: {len(df)}")
        
        # 1. Define the folder name
        output_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')
        
        # 2. Create the folder if it doesn't exist
        os.makedirs(output_folder, exist_ok=True)
        
        # 3. Join the folder and filename safely
        filename = 'lpd_products_raw.csv'
        file_path = os.path.join(output_folder, filename)
        
        print(f"\nSuccess! Extracted {len(df)} total rows.")
        
        # 4. Save to the new path
        df.to_csv(file_path, index=False)
        print(f"Saved to {file_path}")
    else:
        print("No data extracted.")

if __name__ == "__main__":
    run_scraper()