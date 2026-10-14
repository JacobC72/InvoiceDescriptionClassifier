from src.description_parsing import parse_attributes
import pandas as pd
import re
from rapidfuzz import fuzz, process


def get_candidates(df, attrs):   
    candidates = df.copy()
    
    # --- LEVEL 1: Dimensions (Strict +/- 10mm) ---
    if attrs['height']:
        candidates = candidates[
            (candidates['Height_int'] >= attrs['height']-10) & 
            (candidates['Height_int'] <= attrs['height']+10)
        ]
    if attrs['width']:
        candidates = candidates[
            (candidates['Width_int'] >= attrs['width']-10) & 
            (candidates['Width_int'] <= attrs['width']+10)
        ]
        
    if candidates.empty: return None, 0, "No Dim Match"

    # --- LEVEL 2: Fire Rating (Strict) ---
    # If input says FD30, ONLY show FD30. 
    # If input is silent, allow both (but maybe penalize FD30 later).
    if attrs['fire_rating'] > 0:
        candidates = candidates[candidates['Fire_Rating_Inf'] == attrs['fire_rating']]
        
    if candidates.empty: return None, 0, "No Fire Match"
    return candidates

def check_glazing_penalty(row, input_intent):
        """
        Calculates penalty based on mismatch between Input Intent and Catalog Reality.
        row['Glazing_Type'] is inferred from the Catalog (glazed/unglazed/solid)
        input_intent is extracted from the messy string (glazed/unglazed/None)
        """
        
        # 1. If user didn't specify (None), be lenient but prefer Solid
        if input_intent is None:
            if row['Glazing_Type'] != 'solid':
                return 10 # Slight preference for Solid if user says nothing
            return 0

        catalog_type = row['Glazing_Type']

        # 2. Perfect Match
        if input_intent == catalog_type:
            return 0

        # 3. User wants GLAZED
        if input_intent == 'glazed':
            if catalog_type == 'unglazed': return 30 # Big mismatch (Missing component)
            if catalog_type == 'solid':    return 30 # Big mismatch (Completely wrong type)

        # 4. User wants UNGLAZED
        if input_intent == 'unglazed':
            if catalog_type == 'glazed':   return 30 # Big mismatch (Has unwanted glass)
            if catalog_type == 'solid':    return 30 # Big mismatch (No aperture for glass)

        return 0

def check_finish_penalty(row, input_intent):
    """
    Calculates penalty based on Finish mismatch.
    Includes 'Default Bias' and 'Black Door Exception'.
    """
    row_finish = str(row.get('Finish', '')).lower()
    
    # CASE A: User said NOTHING (Default Bias)
    if not input_intent:
        if any(x in row_finish for x in ['white', 'primed', 'black', 'grey', 'paint']):
            return 15  
        return 0

    # CASE B: Perfect Match
    if input_intent in row_finish:
        return 0
        
    # CASE C: Synonyms & Exceptions
    
    # 1. White/Primed Equivalence
    if input_intent == 'white' and 'primed' in row_finish: return 0
    if input_intent == 'primed' and 'white' in row_finish: return 0
    
    # 2. Oak/Unfinished Equivalence
    # if input_intent == 'oak' and 'unfinished' in row_finish: return 0 
    
    # 3. THE FIX: The "Black Door" Exception
    # If both User and Row mention "Black", ignore the distinction between 
    # "Primed" and "Pre-finished" because manufacturers confuse them.
    if 'black' in input_intent and 'black' in row_finish:
        return 0
        
    # Mismatch Found
    return 25

def find_hierarchical_match(messy_input, df):
    attrs = parse_attributes(messy_input)

    candidates = get_candidates(df, attrs)

    # Handle Error Case (No candidates found)
    if isinstance(candidates, tuple): 
        # Unpack the error tuple (None, 0, "Error Message")
        # And add an empty DataFrame as the 4th return value to prevent unpacking errors
        return candidates[0], candidates[1], candidates[2], pd.DataFrame()

    # --- LEVEL 3: Glazing Check (Penalty-based) ---
    # We don't filter strict here (in case data is bad), but we apply a score penalty

    # --- LEVEL 4: Keyword Matching (The Model Name) ---
    # Match input "Ashford" against clean Model Keywords "Ashford"
    def get_score(row):
        # 1. Normalize both inputs to lowercase/stripped
        # This ensures "Salerno" matches "salerno" perfectly (Score 100)
        input_text = attrs['clean_text'].lower().strip()
        model_keywords = str(row['Model_Keywords']).lower().strip()
        
        # 2. Permissive Score (0.9 weight)
        score_perm = fuzz.token_set_ratio(input_text, model_keywords)
        
        # 3. Strict Score (0.1 weight)
        score_strict = fuzz.ratio(input_text, model_keywords)
        
        final_base = (score_perm * 0.9) + (score_strict * 0.1)
        
        # 4. Penalties
        total_penalty = 0
        if attrs['fire_rating'] == 0 and row['Fire_Rating_Inf'] > 0:
            total_penalty += 25
            
        finish_p = check_finish_penalty(row, attrs['finish'])
        glazing_p = check_glazing_penalty(row, attrs['glazing'])
        
        total_penalty += finish_p + glazing_p
        
        return max(0, final_base - total_penalty)

    candidates['final_score'] = candidates.apply(get_score, axis=1)
    
    # Sort and return best
    best_match = candidates.loc[candidates['final_score'].idxmax()]
    
    return best_match.name, best_match['final_score'], best_match['Parent_Product_Page'], candidates