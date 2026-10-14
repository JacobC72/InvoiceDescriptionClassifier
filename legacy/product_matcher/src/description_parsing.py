import pandas as pd
import re
from rapidfuzz import fuzz, process

def extract_glazing_intent(text):
        """
        Detects if user wants Glazed or Unglazed, handling typos.
        Returns: 'glazed', 'unglazed', or None
        """
        text = text.lower()
        
        # Synonyms for 'Glazed' (Glass installed)
        glazed_synonyms = ['glazed', 'glz', 'glass', 'vision', 'clear', 'obscure', 'etched']
        
        # Synonyms for 'Unglazed' (Ready for glass, but no glass)
        unglazed_synonyms = ['unglazed', 'no glass', 'beaded']

        # Check for exact substring first (fastest/safest)
        if 'unglazed' in text: return 'unglazed'
        if 'glazed' in text: return 'glazed'

        # If not found, fuzzy check specific words to catch "Glz" or "Glased"
        tokens = text.split()
        for token in tokens:
            # Check against Glazed synonyms
            match_g, score_g, _ = process.extractOne(token, glazed_synonyms, scorer=fuzz.ratio)
            if score_g > 85: # High threshold to avoid false positives
                return 'glazed'
                            
            # Check against Unglazed synonyms
            match_u, score_u, _ = process.extractOne(token, unglazed_synonyms, scorer=fuzz.ratio)
            if score_u > 85:
                return 'unglazed'
                
        return None # Intent is "Standard/Solid" or "Unknown"

# --- Helper: Extract Finish Intent ---
def extract_finish_intent(text):
    """
    Detects finish requirements.
    Returns: 'unfinished', 'prefinished', 'primed', 'white', 'oak', 'walnut', or None
    """
    text = text.lower()
    
    # Priority 1: Explicit Finish States
    if 'pre-finished' in text or 'prefinished' in text or 'pre finished' in text:
        return 'prefinished'
    if 'unfinished' in text or 'un finished' in text:
        return 'unfinished'
    if 'primed' in text:
        return 'primed'

# Standard Imperial to Metric Conversion Map for UK Doors
IMPERIAL_TO_MM = {
    # Heights
    78: 1981,  # Standard UK Height (6'6")
    80: 2032,  # Standard (6'8")
    84: 2134,  # Standard (7'0")
    # Widths
    15: 381, 18: 457, 21: 533, 24: 610, 
    27: 686, 28: 711, 30: 762, 32: 813, 
    33: 838, 34: 864, 36: 914, 
    42: 1067, 48: 1219, 54: 1372, 60: 1524
}

def parse_attributes(text):
    text = text.lower()
    attrs = {
        'fire_rating': 0,
        'glazing': None,
        'finish':None,
        'height': None,
        'width': None,
        'clean_text': text # Text with dims/attributes removed for clearer matching
    }
    
# --- STEP 1: Extract & Remove Fire Rating (CRITICAL) ---
    # We remove this matching text immediately so "30" isn't read as a width later.
    fire_match = re.search(r'(fd\s?30|30\s?min)', text)
    if fire_match:
        attrs['fire_rating'] = 30
        text = text.replace(fire_match.group(0), ' ') # Remove from string

    fire_match_60 = re.search(r'(fd\s?60|60\s?min)', text)
    if fire_match_60:
        attrs['fire_rating'] = 60
        text = text.replace(fire_match_60.group(0), ' ')

    # --- STEP 2: Extract Dimensions (Metric OR Imperial) ---
    
    # Find all integers in the remaining text
    # This regex catches numbers like 1981, 762, 30, 78
    raw_numbers = [int(n) for n in re.findall(r'\d+', text)]
    
    height_candidate = None
    width_candidate = None

    # Logic A: Look for Metric (Standard door height is usually ~1981-2040)
    metrics = [n for n in raw_numbers if n > 500] # 500mm+ 
    
    # Logic B: Look for Imperial (Standard door height 78-84, width 15-48)
    imperials = [n for n in raw_numbers if 10 <= n <= 96]
    
    if len(metrics) >= 2:
        # We found two metric numbers (e.g. 1981, 762)
        metrics.sort(reverse=True) # Sort Descending
        height_candidate = metrics[0] # Taller is Height
        width_candidate = metrics[1]  # Narrower is Width
        
    elif len(imperials) >= 2:
        # We found two imperial numbers (e.g. 30, 78) OR (78, 30)
        # Check if they exist in our conversion map
        
        # 1. Convert everything valid to MM
        converted = [IMPERIAL_TO_MM.get(n) for n in imperials if n in IMPERIAL_TO_MM]
        
        # 2. Assign if we have at least 2 valid conversions
        if len(converted) >= 2:
            converted.sort(reverse=True) # Sort Descending
            height_candidate = converted[0] # 1981 (from 78)
            width_candidate = converted[1]  # 762 (from 30)

    # Assign to attributes
    attrs['height'] = height_candidate
    attrs['width'] = width_candidate
 
    attrs['glazing'] = extract_glazing_intent(text)
    attrs['finish'] = extract_finish_intent(text) # <--- Extract Finish
        
    # 4. Clean the text for the fuzzy matcher
    # Remove numbers, 'fd30', 'mm', to leave just the name (e.g. "Ashford")
    remove_patterns = [r'\d+\s*x\s*\d+', # Matches "1981x762", "1981 x 762", "27x78"
                        r'\d+mm',         # Remove '1981mm'
                        # --- THE FIX ---
                        # Old: r'\d+', 
                        # New: r'\b\d+\b' 
                        # Matches "1981" but IGNORES "4P", "DX30", "2L"
                        #r'\b\d+\b',       # Remove any remaining standalone numbers
                        r'\d+"',          # Remove "30"" (inches quote)

                        # Removes standalone numbers that are 10 or greater (e.g., 762, 1981, 10, 25)
                        # Keeps single-digit numbers (1, 2, 3, 4, 6, 9)
                        r'\b\d{2,}\b', 

                        r'\d+inch',       # Remove "30inch"
                        r'unglazed', 
                        r'glazed',        # Remove attributes
                        # Remove finish keywords from the search text so they don't pollute the model match
                        r'pre-finished', 
                        r'prefinished', 
                        r'pre finished',
                        r'unfinished',
                        r'un finished',
                        r'door', 
                        r'primed',
                        r'white', 
                        r'\bx\b',         # Remove standalone 'x' (cleanup)
                        #r'\s+'            # Collapse spaces
                        ]
    clean_t = text
    for p in remove_patterns:
        clean_t = re.sub(p, '', clean_t)
    attrs['clean_text'] = clean_t.strip()
    
    return attrs