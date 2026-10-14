import pandas as pd
import re
import os

# --- 1. Define Helper Functions ---

def extract_deanta_dims(val):
    """
    Parses strings like "1981 x 533 x 45 mm" into (Height, Width).
    Assumes standard ordering or sorts by size (Height > Width > Thickness).
    """
    if pd.isna(val): return None, None
    
    # Extract all numbers
    numbers = [int(n) for n in re.findall(r'\d+', str(val))]
    
    # We expect at least 2 numbers (Height and Width)
    # Deanta format is usually Height x Width x Thickness
    if len(numbers) >= 2:
        # Sort descending: usually [1981, 762, 35]
        # Height is largest, Width is second largest
        numbers.sort(reverse=True)
        return numbers[0], numbers[1]
        
    return None, None

def enrich_deanta_data(df):
    # 1. Infer Fire Rating 
    # Deanta puts "FD30" directly in the title very reliably.
    def get_fire_rating(row):
        text = str(row['Parent_Product_Page'])
        # Also check the scraped 'Fire Rated' column if it exists and title fails
        if 'Fire Rated' in row and pd.notna(row['Fire Rated']):
            text += " " + str(row['Fire Rated'])

        if re.search(r'fd30|30\s?min', text, re.IGNORECASE):
            return 30
        if re.search(r'fd60|60\s?min', text, re.IGNORECASE):
            return 60
        return 0 

    # 2. Infer Glazing Status
    def get_glazing(row):
        text = str(row['Parent_Product_Page']).lower()
        if 'unglazed' in text: return 'unglazed'
        if 'glazed' in text: return 'glazed'
        if 'glass' in text: return 'glazed'
        return 'solid'  

    # Apply inferences
    df['Fire_Rating_Inf'] = df.apply(get_fire_rating, axis=1)
    df['Glazing_Type'] = df.apply(get_glazing, axis=1)
    
    # 3. Create Clean Model Keywords
    stop_words = ['door', 'internal', 'external', 'pre-finished', 'prefinished',
                  'unfinished', 'fd30', 'fire', 'with', 'glass', 'fd60',
                  'primed', 'white', 'mm', 'inch',
                  'glazed', 'unglazed', 'deanta', 'interior']
    
    def clean_model_name(text):
        text = str(text).lower()
        tokens = re.findall(r'\w+', text)
        unique_tokens = [t for t in tokens if t not in stop_words and not t.isdigit()]
        return " ".join(unique_tokens)

    df['Model_Keywords'] = df['Parent_Product_Page'].apply(clean_model_name)
    
    return df

def deanta_clean(df):
    # 1. Filter for Doors only (Is_Variant_Row == True)
    # We explicitly make a copy to avoid SettingWithCopy warnings
    df['category'] = df['Source_URL'].str.extract(r'/products/([^/]+)/')
    df = df[df['category'] == "internal-doors"].copy()
    
    # 2. Rename Title to match LPD schema
    df = df.rename(columns={'Product_Title': 'Parent_Product_Page'})
    df = df.rename(columns={'Finish': 'Finish_Type'})
    
    # 3. Extract Dimensions from 'Variant_Value'
    # Apply function and split result into two new columns
    dims = df['Variant_Value'].apply(extract_deanta_dims)
    df['Height_int'] = [d[0] for d in dims]
    df['Width_int']  = [d[1] for d in dims]

    # 4. Enrich (Fire, Glazing, Keywords)
    df = enrich_deanta_data(df)
    
    # 5. Select Final Columns to match LPD output
    keep_cols = [
        'Parent_Product_Page', 
        'Height_int', 
        'Width_int', 
        'Fire_Rating_Inf', 
        'Glazing_Type',
        'Finish_Type',
        'Model_Keywords'
    ]
    
    # Only keep columns that actually exist (just in case)
    final_cols = [c for c in keep_cols if c in df.columns]
    
    return df[final_cols]

# --- Main Execution ---
if __name__ == "__main__":
    # 1. Setup Paths
    current_script_folder = os.path.dirname(os.path.abspath(__file__))
    input_path = os.path.join(current_script_folder, '..', 'data', 'deanta_products_raw.csv')
    
    output_folder = os.path.join(current_script_folder, '..', 'data')
    output_path = os.path.join(output_folder, 'deanta_doors_clean.csv')

    # 2. Process
    if os.path.exists(input_path):
        print(f"Reading from: {input_path}")
        deanta_df = pd.read_csv(input_path)
        
        cleaned_df = deanta_clean(deanta_df)
        
        print(f"Cleaning complete. Rows: {len(cleaned_df)}")
        print(cleaned_df.head())
        
        cleaned_df.to_csv(output_path, index=False)
        print(f"Saved to: {output_path}")
    else:
        print(f"Error: Input file not found at {input_path}")