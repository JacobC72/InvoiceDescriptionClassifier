import pandas as pd
import re
from rapidfuzz import fuzz, process
import os

# --- Helper: Normalize Reference Data ---
def clean_dimension(val):
    """
    Converts dimensions like '686mm / 27"' to pure integers (e.g., 686).
    It prioritizes the value before the '/' separator to avoid merging mm and inches.
    """
    if pd.isna(val): 
        return None
    
    val_str = str(val)
    
    # Step 1: Split by slash to separate Metric (left) from Imperial (right)
    # Input: "686mm / 27""  ->  Result: ["686mm ", " 27"""]
    parts = val_str.split('/')
    
    # Step 2: Take the first part (the mm part)
    metric_part = parts[0]
    
    # Step 3: Extract the first sequence of digits found
    match = re.search(r'(\d+)', metric_part)
    
    if match:
        return int(match.group(1))
    return None

# Create a combined search text column for fuzzy matching
# We combine Title + Finish + Colour to help the matcher
#cols_to_combine = ['Parent_Product_Page', 'Finish Type', 'Colour']
#ref_df['Search_Text'] = ref_df['Parent_Product_Page'].apply(
#    lambda x: ' '.join(x.dropna().astype(str)), axis=1
#).str.lower()

def enrich_reference_data(df):
    # 1. Infer Fire Rating from Title or Code if column is NaN
    # Look for 'FD30', 'FD60', or '30 Minute'
    def get_fire_rating(row):
        #text = str(row['Parent_Product_Page']) + " " + str(row.name) # name is the Index (Code)
        if re.search(r'fd30|30\s?min', str(row['Fire Rating']), re.IGNORECASE):
            return 30
        if re.search(r'fd60|60\s?min', str(row['Fire Rating']), re.IGNORECASE):
            return 60
        return 0 # Non-fire rated

    # 2. Infer Glazing Status (Glazed vs Unglazed/Solid)
    def get_glazing(row):
        text = str(row['Parent_Product_Page']).lower()
        if 'unglazed' in text: return 'unglazed'
        if 'glazed' in text: return 'glazed'
        return 'solid' # Default assumption if neither specified

    # Apply inferences
    df['Fire_Rating_Inf'] = df.apply(get_fire_rating, axis=1)
    df['Glazing_Type'] = df.apply(get_glazing, axis=1)
    
    # 3. Create a Clean "Model Name" for matching
    # Remove generic words to leave only the unique identifier (e.g., "Ashford", "York")
    stop_words = ['door', 'internal', 'external', 'pre','finished', 
                  'primed', 'unfinished', 'white', 'mm', 'inch',
                    'glazed', 'unglazed']
    
    def clean_model_name(text):
        text = str(text).lower()
        tokens = re.findall(r'\w+', text)
        # Keep tokens that are NOT in stop words and NOT numbers
        unique_tokens = [t for t in tokens if t not in stop_words and not t.isdigit()]
        return " ".join(unique_tokens)

    df['Model_Keywords'] = df['Parent_Product_Page'].apply(clean_model_name)
    
    return df

def lpd_clean(df):
    df['category'] = df['Breadcrumb_Path'].str.split('|').str[2].str.strip()
    df = df[df['category'] == "Internal Doors"].copy()

    # Apply cleaning to create 'int' columns for comparison
    df['Height_int'] = df['Height'].apply(clean_dimension)
    df['Width_int'] = df['Width'].apply(clean_dimension)

    df = enrich_reference_data(df)

    df = df.rename(columns={'Finish Type': 'Finish'})

    # Select Final Columns to match output
    keep_cols = [
        'Parent_Product_Page', 
        'Height_int', 
        'Width_int', 
        'Fire_Rating_Inf', 
        'Glazing_Type',
        'Finish',
        'Model_Keywords'
    ]
    
    # Only keep columns that actually exist (just in case)
    final_cols = [c for c in keep_cols if c in df.columns]
    
    return df[final_cols]

if __name__ == "__main__":
    # 1. Get the folder where THIS file (catalog_clean.py) is located
    # This resolves to your absolute path ending in '.../src'
    current_script_folder = os.path.dirname(os.path.abspath(__file__))

    # 2. Build the path dynamically
    # Go up one level ('..') to get out of 'src', then go into 'data'
    file_path = os.path.join(current_script_folder, '..', 'data', 'lpd_products_raw.csv')

    # 3. Read the file
    lpd_df = pd.read_csv(file_path)
    lpd_df = lpd_clean(lpd_df)

    # 1. Define the folder name
    output_folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')

    # 2. Create the folder if it doesn't exist
    os.makedirs(output_folder, exist_ok=True)

    # 3. Join the folder and filename safely
    filename = 'lpd_doors_clean.csv'
    file_path = os.path.join(output_folder, filename)

    # 4. Save to the new path
    lpd_df.to_csv(file_path, index=False)