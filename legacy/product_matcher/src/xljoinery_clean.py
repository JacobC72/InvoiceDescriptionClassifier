import pandas as pd
import re
import os

def clean_dimension(dim_str):
    """
    Parses '1981 x 838 x 35 mm' into (1981, 838).
    Returns (None, None) if invalid.
    """
    if pd.isna(dim_str):
        return None, None
    
    # Normalize: "1981 x 838" or "1981x838" or "1981_x_838"
    clean = str(dim_str).lower().replace('_', ' ').replace('mm', '').strip()
    
    # Look for at least 2 numbers separated by 'x'
    # Match: 1981 x 838
    match = re.search(r'(\d+)\s*x\s*(\d+)', clean)
    
    if match:
        h = int(match.group(1))
        w = int(match.group(2))
        
        # Standardize: Height is usually the larger number
        return (max(h, w), min(h, w))
    
    return None, None

def extract_finish(row):
    """
    Infers finish from Product Name or Finish column if available.
    """
    # Combine relevant text fields for search
    text = str(row['Product_Name']).lower()
    if 'Finish' in row and pd.notna(row['Finish']):
        text += " " + str(row['Finish']).lower()
    #if 'Colour Description' in row and pd.notna(row['Colour Description']):
    #    text += " " + str(row['Colour Description']).lower()

    # Priority Logic
    #if 'laminate' in text or 'lam ' in text: return 'Laminate'
    #if 'white' in text and 'primed' in text: return 'White Primed'
    if 'pre-finished' in text or 'prefinished' in text: return 'Pre-Finished'
    if 'unfinished' in text: return 'Unfinished'
    if 'primed' in text: return 'Primed'
    #if 'oak' in text: return 'Oak' # Often implies Unfinished Oak if not specified
    #if 'walnut' in text: return 'Walnut'
    #if 'white' in text: return 'White'
    #if 'grey' in text: return 'Grey'
    #if 'black' in text: return 'Black'
    #if 'pine' in text: return 'Pine'
    
    return 'Unknown'

def get_glazing_type(text):
    text = str(text).lower()
    if 'unglazed' in text: return 'unglazed'
    if 'glazed' in text or 'glass' in text or 'vision' in text or 'light' in text: return 'glazed'
    return 'solid'

def get_fire_rating(row):
    """
    Detects FD30/FD60 in Name or SKU.
    """
    text = (str(row['Product_Name']) + " " + str(row.get('SKU', ''))).lower()
    
    if re.search(r'fd\s?30|30\s?min', text): return 30
    if re.search(r'fd\s?60|60\s?min', text): return 60
    return 0

def clean_model_keywords(text):
    """
    Removes noise to leave the core model name (e.g., "Ravenna").
    """
    text = str(text).lower()
    
    stop_words = [
        'internal', 'external', 'door', 'xl', 'joinery', 
        'laminate', 'primed', 'pre','finished', 'prefinished', 'unfinished',
        'finished', 'glazed', 'unglazed', 'solid',
        'with','clear', 'glass', 'original','essential'
        'fd30', 'fd60', 'fire', 'rated', 'mm', 'inch', 'x'
        #'oak', 'walnut', 'pine', 'black', 'umber', 'grey', 'white'
    ]
    
    # Remove numbers
    text = re.sub(r'\d+', '', text)
    
    # Remove stop words
    tokens = re.findall(r'\w+', text)
    clean_tokens = [t for t in tokens if t not in stop_words]
    
    return " ".join(clean_tokens).title()

def run_cleaning_pipeline(input_file, output_file):
    print(f"Reading {input_file}...")
    try:
        df = pd.read_csv(input_file)
    except FileNotFoundError:
        print("Input file not found.")
        return

    print("Processing columns...")

    # 1. Rename Mapping
    # Maps 'Product_Name' -> 'Parent_Product_Page'
    df['Parent_Product_Page'] = df['Product_Name']

    # 2. Extract Dimensions
    dims = df['Dimensions'].apply(clean_dimension)
    df['Height_int'] = [d[0] for d in dims]
    df['Width_int'] = [d[1] for d in dims]

    # 3. Infer Attributes
    df['Fire_Rating_Inf'] = df.apply(get_fire_rating, axis=1)
    df['Glazing_Type'] = df['Product_Name'].apply(get_glazing_type)
    df['Finish'] = df.apply(extract_finish, axis=1)
    
    # 4. Model Keywords
    df['Model_Keywords'] = df['Product_Name'].apply(clean_model_keywords)

    # 5. Select Final Columns
    target_cols = [
        'Parent_Product_Page', 
        'Height_int', 
        'Width_int', 
        'Fire_Rating_Inf', 
        'Glazing_Type', 
        'Finish', 
        'Model_Keywords'
    ]
    
    # Filter to keep only valid rows (must have height/width)
    df_clean = df.dropna(subset=['Height_int', 'Width_int'])[target_cols]

    print(f"Saving {len(df_clean)} rows to {output_file}...")
    df_clean.to_csv(output_file, index=False)
    print("Done.")

if __name__ == "__main__":
    # 1. Get the directory where THIS script is located (e.g., .../project/src)
    current_script_folder = os.path.dirname(os.path.abspath(__file__))

    # 2. Build the path to the 'data' folder relative to the script location
    # Going up one level ('..') to get out of 'src', then into 'data'
    data_dir = os.path.join(current_script_folder, '..', 'data')
    
    # 3. Define Input and Output file names
    INPUT_FILE_NAME = 'xljoinery_products_raw.csv' 
    OUTPUT_FILE_NAME = 'xljoinery_doors_clean.csv'

    # 4. Define full paths
    INPUT_CSV = os.path.join(data_dir, INPUT_FILE_NAME)
    OUTPUT_CSV = os.path.join(data_dir, OUTPUT_FILE_NAME)
# --- RUN PIPELINE ---
    if os.path.exists(INPUT_CSV):
        run_cleaning_pipeline(INPUT_CSV, OUTPUT_CSV)
        
        # Preview
        print("\nPreview of Clean Data:")
        print(pd.read_csv(OUTPUT_CSV).head())
    else:
        print(f"Error: Input file '{INPUT_FILE_NAME}' not found. Please ensure it is in the project's 'data' folder.")