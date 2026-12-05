"""Combineer de twee RIVM-bestanden tot dagelijkse besmettingsmeldingen per provincie.

Verwachte structuur:
RNN/
    data/raw/COVID-19_aantallen_gemeente_per_dag_tm_03102021.csv
    data/raw/COVID-19_aantallen_gemeente_per_dag.csv
    output/
    prepare_data.py

Voer uit vanuit de projectmap:
    .\\.venv\\Scripts\\python.exe .\\prepare_data.py
"""

from pathlib import Path
import pandas as pd

PROJECT_DIR = Path(__file__).resolve().parent
RAW_DIR = PROJECT_DIR / "data" / "raw"
OUTPUT_DIR = PROJECT_DIR / "output"
OUTPUT_FILE = OUTPUT_DIR / "provincie_dagcijfers.csv"

FILES = [
    RAW_DIR / "COVID-19_aantallen_gemeente_per_dag_tm_03102021.csv",
    RAW_DIR / "COVID-19_aantallen_gemeente_per_dag.csv",
]
REQUIRED_COLUMNS = ["Date_of_publication", "Province", "Total_reported"]


def read_rivm_file(path: Path) -> pd.DataFrame:
    """Lees een RIVM-CSV in en selecteer de kolommen die we nodig hebben."""
    df = pd.read_csv(path, sep=";", encoding="utf-8-sig", low_memory=False)
    df.columns = df.columns.astype(str).str.strip()

    missing = [column for column in REQUIRED_COLUMNS if column not in df.columns]
    if missing:
        raise ValueError(
            f"Kolommen ontbreken in {path.name}: {missing}\n"
            f"Gevonden kolommen: {df.columns.tolist()}"
        )

    df = df[REQUIRED_COLUMNS].copy()
    df["Date_of_publication"] = pd.to_datetime(
        df["Date_of_publication"], errors="coerce"
    )
    df["Province"] = df["Province"].astype("string").str.strip()
    df["Total_reported"] = pd.to_numeric(
        df["Total_reported"], errors="coerce"
    ).fillna(0)

    df = df.dropna(subset=["Date_of_publication", "Province"])
    return df


def main() -> None:
    missing_files = [path for path in FILES if not path.is_file()]
    if missing_files:
        paths = "\n".join(f"- {path}" for path in missing_files)
        raise FileNotFoundError(
            "Een of beide RIVM-bestanden ontbreken. Download beide bestanden "
            "en plaats ze in data/raw/:\n" + paths
        )

    print("RIVM-bestanden inlezen...")
    frames = []
    for path in FILES:
        frame = read_rivm_file(path)
        print(
            f"  {path.name}: {len(frame):,} regels, "
            f"{frame['Date_of_publication'].min().date()} t/m "
            f"{frame['Date_of_publication'].max().date()}"
        )
        frames.append(frame)

    print("Bestanden samenvoegen en per provincie optellen...")
    data = pd.concat(frames, ignore_index=True)

    daily = (
        data.groupby(["Date_of_publication", "Province"], as_index=False)["Total_reported"]
        .sum()
    )

    wide = daily.pivot(
        index="Date_of_publication",
        columns="Province",
        values="Total_reported",
    ).sort_index()

    # Maak alle kalenderdagen aanwezig en vul ontbrekende combinaties met nul.
    all_dates = pd.date_range(wide.index.min(), wide.index.max(), freq="D")
    wide = wide.reindex(all_dates, fill_value=0)
    wide.index.name = "Date"
    wide.columns.name = None
    wide = wide.fillna(0).round().astype("int64")

    provinces = wide.columns.astype(str).tolist()
    print(f"\nAantal dagen: {len(wide)}")
    print(f"Aantal provincies: {len(provinces)}")
    print("Provincies:", ", ".join(provinces))
    print(f"Periode: {wide.index.min().date()} t/m {wide.index.max().date()}")

    if len(provinces) != 12:
        raise ValueError(
            f"Er zijn {len(provinces)} provincies gevonden in plaats van 12. "
            "Controleer de bronbestanden en de provincienamen."
        )

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    wide.to_csv(OUTPUT_FILE, encoding="utf-8-sig")

    print("\nEerste 5 dagen:")
    print(wide.head().to_string())
    print("\nLaatste 5 dagen:")
    print(wide.tail().to_string())
    print(f"\nKlaar! Bestand opgeslagen: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
