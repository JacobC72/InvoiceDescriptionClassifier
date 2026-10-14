import pandas as pd
from sklearn.model_selection import train_test_split
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # legacy/classifier

RANDOM_STATE = 42
LABELED_PATH = ROOT / "data" / "raw" / "final_labeled.csv"
TEST_SIZE = 0.2

def load_and_clean(csv_path):
    df = pd.read_csv(csv_path)
    # drop empty descriptions
    df = df.dropna(subset=["Description"])
    #convert to lower case and remove leading/trailing spaces
    df["Description"] = df["Description"].str.lower().str.strip()
    return df

def invoice_level_split(df, test_size=0.2, random_state=42):
    invoice_ids = df["InvoiceID"].unique()
    train_ids, test_ids = train_test_split(invoice_ids, test_size=test_size, random_state=random_state)
    return (
        df[df["InvoiceID"].isin(train_ids)],
        df[df["InvoiceID"].isin(test_ids)]
    )

if __name__ == "__main__":
    raw_path = Path(LABELED_PATH)
    df = load_and_clean(raw_path)
    train_df, test_df = invoice_level_split(df)
    train_df.to_csv(ROOT / "data/processed/train.csv", index=False)
    test_df.to_csv(ROOT / "data/processed/test.csv", index=False)
    print("Data cleaned and split.")