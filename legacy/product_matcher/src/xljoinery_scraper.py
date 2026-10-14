import requests
from bs4 import BeautifulSoup
import json
import re
import time
import random
import pandas as pd
import os

class XLJoineryScraper:
    def __init__(self, start_url="https://xljoinery.co.uk/products/internal-doors/interior-doors-all/", max_pages=12):
        self.start_url = start_url
        self.max_pages = max_pages
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        self.all_data = []

    def get_product_links(self, page_num):
        url = f"{self.start_url}page/{page_num}/"
        print(f"Scraping Listing Page: {url}")
        
        try:
            time.sleep(random.uniform(1.0, 2.0))
            
            response = requests.get(url, headers=self.headers, timeout=30)
            if response.status_code != 200:
                print(f"  [!] Failed to load page {page_num} (Status: {response.status_code})")
                return []
                
            soup = BeautifulSoup(response.content, 'html.parser')
            links = set()
            
            for a_tag in soup.find_all('a', href=True):
                href = a_tag['href']
                if '/product/' in href and '/products/' not in href and 'add-to-cart' not in href:
                    if href.startswith('/'):
                        href = "https://xljoinery.co.uk" + href
                    links.add(href)

            return list(links)

        except Exception as e:
            print(f"  [!] Error on page {page_num}: {e}")
            return []

    def _get_specifications(self, soup):
        """
        Extracts key-value pairs from the product specifications table using multiple fallback strategies.
        """
        specs = {}
        target_table = None
        
        # Strategy 1: Look for the standard WooCommerce 'shop_attributes' table
        target_table = soup.find('table', class_='shop_attributes')
        
        # Strategy 2: If not found, check inside the 'Additional Information' tab content
        if not target_table:
            additional_info_tab = soup.find('div', id='tab-additional_information')
            if additional_info_tab:
                target_table = additional_info_tab.find('table')
        
        # Strategy 3: Final fallback to check any table with known attribute keywords
        if not target_table:
            for table in soup.find_all('table'):
                text_content = table.get_text().lower()
                if 'family' in text_content or 'finish' in text_content or 'material' in text_content:
                    target_table = table
                    break
        
        if target_table:
            for tr in target_table.find_all('tr'):
                th = tr.find('th')
                td = tr.find('td')
                
                if th and td:
                    key = th.get_text(strip=True).rstrip(':')
                    value = td.get_text(strip=True)
                    specs[key] = value
                    
        return specs

    def parse_product_json(self, product_url):
        try:
            time.sleep(random.uniform(0.5, 1.0))
            response = requests.get(product_url, headers=self.headers, timeout=30)
            soup = BeautifulSoup(response.content, 'html.parser')
            
            # --- 1. TITLE ---
            product_title = "Unknown"
            title_tag = soup.find('h1', class_='product_title') or soup.find('h1', class_='entry-title') or soup.find('h1')
            if title_tag:
                product_title = title_tag.get_text(strip=True)
            else:
                slug = product_url.strip('/').split('/')[-1]
                product_title = slug.replace('-', ' ').title()

            # --- 2. SPECIFICATIONS ---
            product_specs = self._get_specifications(soup)

            # --- 3. VARIATIONS JSON ---
            form = soup.find('form', class_='variations_form')
            
            if not form or 'data-product_variations' not in form.attrs:
                return []

            json_str = form['data-product_variations']
            if not json_str: return []
                
            try:
                variations = json.loads(json_str)
            except json.JSONDecodeError:
                return []

            if not variations or isinstance(variations, bool):
                return []

            extracted_rows = []

            for v in variations:
                sku = v.get('sku', '')
                price = v.get('display_price', 0)
                attributes = v.get('attributes', {})
                
                size_str = "Unknown"
                for key, val in attributes.items():
                    if 'size' in key or 'width' in key or 'height' in key:
                        size_str = val
                        break
                
                clean_size = size_str.replace('-', ' ').replace('_', ' ')

                # Build the base row
                row_data = {
                    'Product_Name': product_title,
                    'Dimensions': clean_size,
                    'SKU': sku,
                    'Price': price,
                    'Source_URL': product_url
                }
                
                # Merge the specifications into this row
                row_data.update(product_specs)
                
                extracted_rows.append(row_data)
                
            return extracted_rows

        except Exception as e:
            print(f"  [!] Error parsing {product_url}: {e}")
            return []

    def run(self):
        print("--- Starting Robust XL Joinery Scraper (v6 + Tab Fix) ---")
        
        for page in range(1, self.max_pages + 1):
            links = self.get_product_links(page)
            print(f"  -> Page {page}: Found {len(links)} products.")
            
            for link in links:
                data = self.parse_product_json(link)
                if data:
                    self.all_data.extend(data)
        
        if self.all_data:
            df = pd.DataFrame(self.all_data)
            # 1. Define the folder name
            output_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')
            
            # 2. Create the folder if it doesn't exist
            os.makedirs(output_folder, exist_ok=True)
            
            # 3. Join the folder and filename safely
            filename = 'xljoinery_products_raw.csv'
            file_path = os.path.join(output_folder, filename)

            df.to_csv(file_path, index=False)
            print(f"\nSuccess! Saved {len(df)} rows to {file_path}")

            print("\nSample Data (Check for Spec Columns):")
            # Select key columns + some spec columns to confirm extraction
            spec_columns = ['Family', 'Finish', 'Material', 'Glazing Type']
            # Only select columns that exist in the DataFrame
            display_columns = [col for col in ['Product_Name', 'SKU', 'Dimensions', 'Price'] + spec_columns if col in df.columns]
            print(df[display_columns].head(2).to_string())
        else:
            print("\nNo data extracted.")

if __name__ == "__main__":
    scraper = XLJoineryScraper()
    scraper.run()