import pandas as pd

files = [
    'processed/company_features.parquet',
    'processed/district_economics_cbp.parquet',
    'processed/politician_features.parquet',
]

for f in files:
    df = pd.read_parquet(f)
    print(f'=== {f} ===')
    print(f'Shape: {df.shape}')
    print(f'Columns: {list(df.columns)}')
    print(df.dtypes)
    print()
    print(df.head(3).to_string())
    print()
